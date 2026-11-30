function driveSearchFiles(params) {
  const query = String(params.query || '').trim();
  const limit = Math.max(1, Math.min(Number(params.limit || 20), 100));
  if (!query) return [];

  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];
  return allowedNames
    .filter(function(name) {
      return name.toLowerCase().indexOf(query.toLowerCase()) !== -1;
    })
    .slice(0, limit)
    .map(function(name) {
      const file = getUniqueAllowedRootSheet(name);
      if (!file) return null;
      return {
        name: file.getName(),
        id: file.getId(),
        type: 'application/vnd.google-apps.spreadsheet',
        updatedAt: file.getLastUpdated().toISOString(),
        url: file.getUrl()
      };
    })
    .filter(function(file) {
      return file !== null;
    });
}
