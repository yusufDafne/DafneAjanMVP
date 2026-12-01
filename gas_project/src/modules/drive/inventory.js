function driveListSharedDrives(params) {
  const options = {
    pageSize: boundedDrivePageSize_(params.pageSize),
    fields: 'nextPageToken,drives(id,name)'
  };
  if (params.pageToken) options.pageToken = boundedDrivePageToken_(params.pageToken);
  const response = Drive.Drives.list(options);
  return {
    drives: (response.drives || []).map(function(drive) {
      return {
        id: String(drive.id || '').slice(0, 256),
        name: String(drive.name || '').slice(0, 500)
      };
    }).filter(function(drive) {
      return drive.id && drive.name;
    }),
    nextPageToken: response.nextPageToken || null
  };
}

function driveInventoryPage(params) {
  const scopeType = String(params.scopeType || '');
  if (scopeType !== 'user' && scopeType !== 'shared_drive') {
    throw new Error('Drive envanter kapsamı geçersiz');
  }
  const pageSize = boundedDrivePageSize_(params.pageSize);
  const options = {
    corpora: scopeType === 'user' ? 'user' : 'drive',
    includeItemsFromAllDrives: true,
    supportsAllDrives: true,
    pageSize: pageSize,
    q: 'trashed = false',
    fields: [
      'nextPageToken',
      'incompleteSearch',
      'files(id,name,mimeType,modifiedTime,webViewLink,size,parents,driveId)'
    ].join(',')
  };
  if (scopeType === 'shared_drive') {
    const driveId = String(params.driveId || '').trim();
    if (!driveId || driveId.length > 256) {
      throw new Error('Shared Drive kimliği geçersiz');
    }
    options.driveId = driveId;
  }
  if (params.pageToken) options.pageToken = boundedDrivePageToken_(params.pageToken);

  const response = Drive.Files.list(options);
  return {
    scopeType: scopeType,
    driveId: scopeType === 'shared_drive' ? options.driveId : null,
    files: (response.files || []).map(function(file) {
      return {
        id: String(file.id || '').slice(0, 256),
        name: String(file.name || '').slice(0, 500),
        mimeType: String(file.mimeType || '').slice(0, 160),
        modifiedTime: file.modifiedTime || null,
        webViewLink: file.webViewLink || null,
        size: file.size || null,
        parents: Array.isArray(file.parents)
          ? file.parents.slice(0, 100).map(function(parent) {
            return String(parent).slice(0, 256);
          })
          : [],
        driveId: file.driveId || (scopeType === 'shared_drive' ? options.driveId : null)
      };
    }).filter(function(file) {
      return file.id && file.name && file.mimeType;
    }),
    nextPageToken: response.nextPageToken || null,
    incompleteSearch: response.incompleteSearch === true
  };
}

function boundedDrivePageSize_(value) {
  const pageSize = value === undefined ? 100 : Number(value);
  if (!Number.isInteger(pageSize) || pageSize < 1 || pageSize > 100) {
    throw new Error('Drive sayfa boyutu 1 ile 100 arasında olmalıdır');
  }
  return pageSize;
}

function boundedDrivePageToken_(value) {
  const token = String(value || '');
  if (!token || token.length > 2048) {
    throw new Error('Drive devam belirteci geçersiz');
  }
  return token;
}
