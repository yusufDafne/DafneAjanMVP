const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

function iterator(items) {
  let i = 0;
  return {hasNext: () => i < items.length, next: () => items[i++]};
}

function file(id, name, mime, owner) {
  return {
    getId: () => id,
    getName: () => name,
    getMimeType: () => mime,
    getOwner: () => (owner ? {getEmail: () => owner} : null),
    getLastUpdated: () => new Date("2026-12-22T08:00:00Z"),
  };
}

test("shared files list only metadata of files shared with Nora", () => {
  let query = "";
  const context = {
    DriveApp: {
      searchFiles(q) {
        query = q;
        return iterator([
          file("s1", "DB_COMPANIES", "application/vnd.google-apps.spreadsheet", "sistem@dafneconstruction.com"),
          file("d1", "Yönerge", "application/vnd.google-apps.document", null),
        ]);
      },
    },
  };
  loadGasSources(context);
  const result = JSON.parse(JSON.stringify(context.driveSharedFilesList({})));
  assert.match(query, /sharedWithMe/);
  assert.match(query, /trashed = false/);
  assert.deepEqual(result.items.map((i) => [i.id, i.kind, i.ownerDomain]),
    [["s1", "sheet", "dafneconstruction.com"], ["d1", "doc", ""]]);
  assert.equal(result.truncated, false);
});

test("docs text reads only approved documents and splits by headings", () => {
  const NORMAL = "NORMAL";
  const para = (text, heading = NORMAL) => ({getText: () => text, getHeading: () => heading});
  const context = {
    DocumentApp: {
      ParagraphHeading: {NORMAL},
      openById: () => ({
        getName: () => "Süreç",
        getBody: () => ({getParagraphs: () => [para("Giriş"), para("Satınalma", "HEADING1"), para("Talep açılır."), para("")]}),
      }),
    },
    DriveApp: {getFileById: () => ({getLastUpdated: () => new Date("2026-12-01T00:00:00Z")})},
  };
  loadGasSources(context);
  const result = JSON.parse(JSON.stringify(context.docsReadText({documentId: "doc1", approvedDocumentIds: ["doc1"]})));
  assert.deepEqual(result.sections, [{heading: "", text: "Giriş"}, {heading: "Satınalma", text: "Talep açılır."}]);
  assert.equal(result.lastUpdated, "2026-12-01T00:00:00.000Z");
  assert.throws(() => context.docsReadText({documentId: "doc2", approvedDocumentIds: ["doc1"]}), /onaylı/);
});
