// scripts/data/client_reader.js
//
// Reads tables and files from the installed game with the readers inside wow.export's own code, in Node with no
// window. client_data.py runs it and does everything else: it finds the game, prepares the readers, fetches the
// published layouts and keys, names every file this writes and checks the results.
//
//     node client_reader.js <job.json>
//
// The job:
//   readers    the part of wow.export's app.js that holds its readers, ending in `module.exports = {...}`
//   work       a folder of this run's own, for wow.export's log and notes
//   game       the game's folder
//   product    the product to open in it, such as wow
//   version    the build that product must be, such as 12.1.7.71586
//   keys       published decryption keys, one "<name> <key>" a line
//   tables     [{name, fdid, layout, out}]: the table, its file ID, its layout file and the CSV to write
//   files      [{fdid, out}]: the file ID and where to write its bytes
//
// Results go to stdout, one JSON object a line, in the job's order:
//   {event: "opened", version, key}
//   {event: "table", name, rows, encrypted_sections, encrypted_rows}
//   {event: "file", fdid, status, detail}     status: ok, absent, not_local, encrypted or failed
//   {event: "error", code, table, detail}     code: absent, not_local, no_layout or failed; the run ends there
//   {event: "network", target}                wow.export's code tried to connect, which it never may
//   {event: "done"}
//
// wow.export's code gets no way to connect to anything: a file the disk lacks is an error, never a download.

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ENGLISH = 2; // wow.export's locale flag for enUS
const ROWS_PER_WRITE = 5000;
const NETWORK_MODULES = new Set(["http", "https", "http2", "net", "tls", "dns", "dgram"]);

const job = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));

const emit = (result) => fs.writeSync(1, JSON.stringify(result) + "\n");
console.log = console.error; // stdout carries results only

class ReadError extends Error {
	constructor(code, detail) {
		super(detail);
		this.code = code;
	}
}

// ---------------------------------------------------------------------------
// wow.export's readers
// ---------------------------------------------------------------------------

function offline(target) {
	return () => {
		emit({ event: "network", target });
		throw new ReadError("failed", `tried to connect through ${target}`);
	};
}

function bundle_require(id) {
	const name = id.replace(/^node:/, "");
	if (NETWORK_MODULES.has(name))
		return new Proxy({}, { get: (_, member) => offline(`${name}.${String(member)}`) });
	if (name.endsWith("mmap.node"))
		return {}; // wow.export's memory mapping, built for its own runtime; files are read into memory instead
	return require(id);
}

function load_readers() {
	const names = ["module", "exports", "require", "nw", "BUILD_RELEASE", "fetch"];
	const run = vm.compileFunction(fs.readFileSync(job.readers, "utf8"), names, { filename: job.readers });
	const nw = { App: { dataPath: job.work, manifest: { version: "" } }, __dirname: job.work };
	const module = { exports: {} };
	run(module, module.exports, bundle_require, nw, true, offline("fetch"));
	return module.exports;
}

const { core, tact_keys, CASCLocal, WDCReader, DBDParser, BufferWrapper, BLTE } = load_readers();

// what the readers use of the app's window
core.view = { config: { cascLocale: ENGLISH }, $watch: (_, changed) => changed(ENGLISH), cacheSize: 0, casc: null };
core.progressLoadingScreen = async () => {};
core.showLoadingScreen = () => {};
core.hideLoadingScreen = () => {};

// ---------------------------------------------------------------------------
// The game
// ---------------------------------------------------------------------------

async function open_game() {
	const game = new CASCLocal(job.game);
	// wow.export's own version downloads from Blizzard what the disk lacks
	game.getDataFileWithRemoteFallback = async (key) => {
		let data;
		try {
			data = await game.getDataFile(key);
		} catch (e) {
			throw new ReadError("not_local", e.message);
		}
		if (!BLTE.BLTEReader.check(data))
			throw new ReadError("not_local", "the data on disk is damaged: " + key);
		return data;
	};
	game.initializeRemoteCASC = async () => {
		throw new ReadError("not_local", "the build's own settings are not on this disk");
	};
	game.prepareListfile = game.prepareDBDManifest = game.loadListfile = async () => {};

	for (const line of fs.readFileSync(job.keys, "utf8").split(/\r?\n/)) {
		const [name, key] = line.trim().split(/\s+/);
		if (key !== undefined)
			tact_keys.addKey(name, key);
	}
	await game.init();
	const index = game.builds.findIndex((build) => build.Product === job.product && build.Version === job.version);
	if (index === -1)
		throw new ReadError("failed", `${job.product} ${job.version} is not installed`);
	await game.load(index);
	emit({ event: "opened", version: game.getBuildName(), key: game.getBuildKey() });
	return game;
}

async function read_file(game, fdid, skip_encrypted) {
	if (!game.fileExists(fdid))
		throw new ReadError("absent", `file ${fdid} is not in this build`);
	const file = await game.getFile(fdid, skip_encrypted, true);
	file.processAllBlocks();
	const size = file.blocks.reduce((sum, block) => sum + block.DecompSize, 0);
	if (file.blockWriteIndex !== size) // wow.export ignores a block it fails to decrypt with a key it has
		throw new ReadError("failed", `file ${fdid} unpacked to ${file.blockWriteIndex} bytes, not ${size}`);
	file.seek(0);
	return file;
}

// ---------------------------------------------------------------------------
// Tables
// ---------------------------------------------------------------------------

// The layout written for exactly this table's shape; a layout that only names the build could be for another shape.
function find_layout(file, hash) {
	const layouts = [...new DBDParser(new BufferWrapper(fs.readFileSync(file))).entries];
	const layout = layouts.find((entry) => entry.layoutHashes.has(hash));
	if (layout === undefined)
		throw new ReadError("no_layout", hash);
	return layout;
}

// A section whose key nobody has published reads as zeros. wow.export skips those that are all zero; skip every one.
function skip_encrypted_sections(reader) {
	for (const section of reader.sections) {
		const key = section.header.tactKeyHash;
		if (key !== 0n && tact_keys.getKey(key.toString(16).padStart(16, "0")) === undefined)
			section.isEncrypted = true;
	}
	return reader.sections.filter((section) => section.isEncrypted);
}

const quote = (text) => /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;

function write_csv(out, schema, id_column, rows) {
	const columns = [];
	for (const [field, type] of schema) {
		if (Array.isArray(type))
			for (let i = 0; i < type[1]; i++)
				columns.push({ name: `${field}_${i}`, value: (row) => [row[field]].flat()[i] });
		else
			columns.push({ name: field, value: field === id_column ? (_, id) => id : (row) => row[field] });
	}
	const cell = (column, row, id) => {
		const value = column.value(row, id);
		if (value === undefined || Array.isArray(value))
			throw new ReadError("failed", `row ${id} has no single value for ${column.name}`);
		return quote(String(value));
	};
	const file = fs.openSync(out, "w");
	try {
		let lines = [columns.map((column) => column.name).join(",")];
		const flush = () => {
			fs.writeFileSync(file, lines.join("\n") + "\n");
			lines = [];
		};
		for (const [id, row] of rows) {
			lines.push(columns.map((column) => cell(column, row, id)).join(","));
			if (lines.length >= ROWS_PER_WRITE)
				flush();
		}
		if (lines.length > 0)
			flush();
	} finally {
		fs.closeSync(file);
	}
}

async function read_table(game, table) {
	const reader = new WDCReader(`DBFilesClient/${table.name}.db2`);
	let id_column;
	reader.loadSchema = async (hash) => {
		const layout = find_layout(table.layout, hash);
		id_column = [...layout.fields].find((field) => field.isID)?.name;
		reader.buildSchemaFromDBDStructure(layout);
	};
	game.getVirtualFileByName = () => read_file(game, table.fdid, true);
	await reader.parse();
	const skipped = skip_encrypted_sections(reader);
	const rows = reader.getAllRows();
	write_csv(table.out, reader.schema, id_column, rows);
	emit({
		event: "table",
		name: table.name,
		rows: rows.size,
		encrypted_sections: skipped.length,
		encrypted_rows: skipped.reduce((sum, section) => sum + section.header.recordCount, 0)
	});
}

// ---------------------------------------------------------------------------
// The job
// ---------------------------------------------------------------------------

function code_of(error) {
	if (error instanceof ReadError)
		return error.code;
	return error instanceof BLTE.EncryptionError ? "encrypted" : "failed";
}

async function main() {
	let table = null;
	try {
		const game = await open_game();
		for (table of job.tables)
			await read_table(game, table);
		table = null;
		for (const { fdid, out } of job.files) {
			try {
				fs.writeFileSync(out, (await read_file(game, fdid, false)).raw);
				emit({ event: "file", fdid, status: "ok", detail: "" });
			} catch (e) {
				emit({ event: "file", fdid, status: code_of(e), detail: e.message });
			}
		}
		emit({ event: "done" });
	} catch (e) {
		console.error(e.stack);
		emit({ event: "error", code: code_of(e), table: table?.name ?? null, detail: e.message });
	}
	process.exit(0);
}

main();
