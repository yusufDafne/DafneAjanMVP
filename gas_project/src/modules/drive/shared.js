// Kök 02/06: Nora hesabıyla paylaşılmış e-tablo ve dokümanlar. Paylaşım = izin; yalnızca metadata
// döner (kimlik, ad, tür, sahibin alan adı, son değişiklik). İçerik okunmaz, Drive taraması yapılmaz.
const SHARED_FILES_MAX = 500;
const SHARED_MIME_KINDS = {
  'application/vnd.google-apps.spreadsheet': 'sheet',
  'application/vnd.google-apps.document': 'doc'
};

function driveSharedFilesList(params) {
  const limit = Math.max(1, Math.min(Number(params.limit || 300), SHARED_FILES_MAX));
  const files = DriveApp.searchFiles(
    "sharedWithMe and trashed = false and (mimeType = 'application/vnd.google-apps.spreadsheet' " +
    "or mimeType = 'application/vnd.google-apps.document')"
  );
  const items = [];
  while (files.hasNext() && items.length < limit) {
    const file = files.next();
    const item = {
      id: String(file.getId()),
      name: String(file.getName()).slice(0, 200),
      kind: SHARED_MIME_KINDS[file.getMimeType()] || 'other',
      ownerDomain: '',
      lastUpdated: null
    };
    try {
      const owner = file.getOwner();
      const email = owner ? String(owner.getEmail() || '') : '';
      item.ownerDomain = email.indexOf('@') === -1 ? '' : email.split('@')[1].toLowerCase();
    } catch (error) {
      item.ownerDomain = '';
    }
    try {
      item.lastUpdated = file.getLastUpdated().toISOString();
    } catch (error) {
      item.lastUpdated = null;
    }
    items.push(item);
  }
  return {items: items, truncated: files.hasNext()};
}
