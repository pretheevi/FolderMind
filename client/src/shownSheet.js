// The sheet of each Excel file that the preview showed last, so that the Test Runner
// can open the same one. Kept until the page is reloaded.
const sheets = new Map(); // file id -> sheet name

export const noteSheet = (fileId, name) => sheets.set(fileId, name);
export const shownSheet = (fileId) => sheets.get(fileId);
