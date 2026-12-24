// Kök 06: kayıtlı (paylaşılmış ve admin'in bilgi kaynağı olarak eklediği) Google Docs belgesinin düz
// metni, başlık bölümlerine ayrılmış. Yazma yok; Python yalnızca kayıtlı kimliği onaylı listeye koyar.
const DOCS_TEXT_MAX_CHARS = 200000;

function docsReadText(params) {
  const id = String(params.documentId || '').trim();
  const approved = Array.isArray(params.approvedDocumentIds)
    ? params.approvedDocumentIds.map(function(item) { return String(item || '').trim(); }) : [];
  if (!id || approved.indexOf(id) === -1) throw new Error('Bu belge onaylı bilgi kaynakları arasında değil');
  const document = DocumentApp.openById(id);
  const paragraphs = document.getBody().getParagraphs();
  const sections = [];
  let current = {heading: '', text: ''};
  let total = 0;
  for (let i = 0; i < paragraphs.length && total < DOCS_TEXT_MAX_CHARS; i++) {
    const paragraph = paragraphs[i];
    const text = String(paragraph.getText() || '').trim();
    if (!text) continue;
    const isHeading = paragraph.getHeading && paragraph.getHeading() !== DocumentApp.ParagraphHeading.NORMAL;
    if (isHeading) {
      if (current.text) sections.push(current);
      current = {heading: text.slice(0, 200), text: ''};
      continue;
    }
    const piece = text.slice(0, DOCS_TEXT_MAX_CHARS - total);
    current.text += (current.text ? '\n' : '') + piece;
    total += piece.length;
  }
  if (current.text) sections.push(current);
  let lastUpdated = null;
  try {
    lastUpdated = DriveApp.getFileById(id).getLastUpdated().toISOString();
  } catch (error) {
    lastUpdated = null;
  }
  return {
    documentId: id,
    name: String(document.getName()).slice(0, 200),
    lastUpdated: lastUpdated,
    sections: sections,
    truncated: total >= DOCS_TEXT_MAX_CHARS
  };
}
