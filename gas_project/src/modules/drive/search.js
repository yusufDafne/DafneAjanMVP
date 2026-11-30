function driveSearchFiles(params) {
  const query = String(params.query || '').trim();
  const limit = Math.max(1, Math.min(Number(params.limit || 20), 100));
  const clauses = [
    "trashed = false",
    "mimeType != 'application/vnd.google-apps.folder'"
  ];
  if (query) {
    const escapedQuery = query.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
    clauses.unshift("title contains '" + escapedQuery + "'");
  }

  const files = DriveApp.searchFiles(clauses.join(' and '));
  const names = [];
  while (files.hasNext() && names.length < limit) {
    names.push(files.next().getName());
  }
  return names;
}
