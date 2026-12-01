const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

function iterator(items) {
  let index = 0;
  return {
    hasNext() {
      return index < items.length;
    },
    next() {
      return items[index++];
    },
  };
}

function createFile(name) {
  return {
    getName() {
      return name;
    },
    getId() {
      throw new Error("file IDs must not be read");
    },
    getLastUpdated() {
      throw new Error("file metadata must not be read");
    },
    getUrl() {
      throw new Error("file URLs must not be read");
    },
    getMimeType() {
      throw new Error("file types must not be read");
    },
  };
}

test("Drive search returns only names for matches across Drive", () => {
  const searchQueries = [];
  const files = [createFile("Yusuf's Notes"), createFile("Other Document")];
  const context = {
    DriveApp: {
      searchFiles(query) {
        searchQueries.push(query);
        return iterator(files);
      },
    },
  };
  loadGasSources(context);

  assert.deepEqual(
    Array.from(context.driveSearchFiles({query: "Yusuf's", limit: 1})),
    ["Yusuf's Notes"],
  );
  assert.equal(searchQueries.length, 1);
  assert.match(searchQueries[0], /title contains 'Yusuf\\'s'/);
  assert.match(searchQueries[0], /trashed = false/);
  assert.match(searchQueries[0], /mimeType != 'application\/vnd\.google-apps\.folder'/);
});

test("empty Drive search can list names but never exposes file details", () => {
  const context = {
    DriveApp: {
      searchFiles() {
        return iterator([createFile("First"), createFile("Second")]);
      },
    },
  };
  loadGasSources(context);

  assert.deepEqual(
    Array.from(context.driveSearchFiles({limit: 2})),
    ["First", "Second"],
  );
});
