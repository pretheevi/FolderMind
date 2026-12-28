// Read an .xlsx file into plain sheets that can be drawn as an HTML table:
// column widths, row heights, merged cells, fonts, fills, borders and alignment.

// Office's default theme, in the order cell colours refer to it
const THEME = ['FFFFFF', '000000', 'E7E6E6', '44546A', '4472C4', 'ED7D31', 'A5A5A5', 'FFC000', '5B9BD5', '70AD47'];

// the workbook's own theme colours, if it has them
function themeColors(workbook) {
  const xml = Object.values(workbook._themes ?? {})[0];
  if (!xml) return THEME;
  const doc = new DOMParser().parseFromString(xml, 'application/xml');
  const names = ['lt1', 'dk1', 'lt2', 'dk2', 'accent1', 'accent2', 'accent3', 'accent4', 'accent5', 'accent6'];
  return names.map((name, i) => {
    const node = doc.getElementsByTagName(`a:${name}`)[0]?.firstElementChild;
    return node?.getAttribute('lastClr') ?? node?.getAttribute('val') ?? THEME[i];
  });
}

function toCss(color, theme) {
  if (!color) return undefined;
  if (color.argb) return `#${color.argb.slice(-6)}`;
  const base = theme[color.theme];
  if (!base) return undefined;
  const tint = color.tint ?? 0; // above 0 lightens, below 0 darkens
  const channel = (at) => {
    const value = parseInt(base.slice(at, at + 2), 16);
    return Math.round(tint > 0 ? value + (255 - value) * tint : value * (1 + tint));
  };
  return `rgb(${channel(0)}, ${channel(2)}, ${channel(4)})`;
}

const BORDER = { medium: '2px solid', thick: '3px solid', double: '3px double', dashed: '1px dashed', dotted: '1px dotted' };

function cellStyle(cell, theme) {
  const { font, fill, border, alignment } = cell.style ?? {};
  const style = {};
  if (font?.bold) style.fontWeight = 700;
  if (font?.italic) style.fontStyle = 'italic';
  if (font?.underline || font?.strike) {
    style.textDecoration = [font.underline && 'underline', font.strike && 'line-through'].filter(Boolean).join(' ');
  }
  if (font?.size) style.fontSize = `${font.size}pt`;
  if (font?.name) style.fontFamily = `"${font.name}", Calibri, sans-serif`;
  if (font?.color) style.color = toCss(font.color, theme);
  if (fill?.type === 'pattern' && fill.pattern !== 'none') style.background = toCss(fill.fgColor, theme);
  for (const side of ['top', 'right', 'bottom', 'left']) {
    const line = border?.[side];
    if (line?.style) {
      style[`border${side[0].toUpperCase()}${side.slice(1)}`] =
        `${BORDER[line.style] ?? '1px solid'} ${toCss(line.color, theme) ?? '#000'}`;
    }
  }
  if (alignment?.horizontal) {
    style.textAlign = ['centerContinuous', 'distributed'].includes(alignment.horizontal) ? 'center' : alignment.horizontal;
  }
  if (alignment?.vertical) style.verticalAlign = alignment.vertical === 'middle' ? 'middle' : alignment.vertical;
  if (alignment?.indent) style.paddingLeft = 4 + alignment.indent * 9;
  return style;
}

function cellText(value, format) {
  if (value === null || value === undefined) return '';
  if (value instanceof Date) return value.toLocaleDateString(undefined, { timeZone: 'UTC' });
  if (typeof value === 'number') {
    const decimals = /\.(0+)/.exec(format ?? '')?.[1].length;
    if (format?.includes('%')) return `${(value * 100).toFixed(decimals ?? 0)}%`;
    return decimals ? value.toFixed(decimals) : String(Math.round(value * 1e10) / 1e10);
  }
  if (typeof value === 'boolean') return value ? 'TRUE' : 'FALSE';
  if (typeof value !== 'object') return String(value);
  if (value.richText) return value.richText.map((part) => part.text).join('');
  if (value.error) return value.error;
  if ('hyperlink' in value) return cellText(value.text, format);
  return cellText(value.result, format); // a formula shows its last result
}

export function columnLetters(number) {
  let letters = '';
  for (let n = number; n > 0; n = Math.floor((n - 1) / 26)) {
    letters = String.fromCharCode(65 + ((n - 1) % 26)) + letters;
  }
  return letters;
}

const columnNumber = (letters) => [...letters].reduce((n, c) => n * 26 + c.charCodeAt(0) - 64, 0);

const EMU = 9525; // Excel measures the place of a picture in these, per pixel
const TYPES = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', bmp: 'image/bmp' };

// Pictures lie on top of the cells. Each has the cell under its top left corner, and
// either its size or the cell under its bottom right corner.
function readPictures(sheet, workbook) {
  return sheet.getImages().flatMap(({ imageId, range }) => {
    const file = workbook.getImage(Number(imageId));
    const type = TYPES[file?.extension?.toLowerCase()];
    if (!type || !file.buffer || !range?.tl) return [];
    const corner = (at) => at && {
      row: at.nativeRow + 1, column: at.nativeCol + 1, down: at.nativeRowOff / EMU, right: at.nativeColOff / EMU,
    };
    return [{ data: file.buffer, type, from: corner(range.tl), to: corner(range.br), size: range.ext }];
  });
}

// Each picture is drawn from the first cell of its row, moved to its own place
function placePictures(pictures, rows, columns) {
  const left = (column) => columns.reduce((sum, c) => sum + (c.number < column ? c.width : 0), 0);
  const top = (row) => rows.reduce((sum, r) => sum + (r.number < row ? r.height : 0), 0);
  for (const { data, type, from, to, size } of pictures) {
    const holder = rows.findLast((r) => r.number <= from.row && r.cells.length) ?? rows.find((r) => r.cells.length);
    if (!holder) continue;
    const x = left(from.column) + from.right;
    const y = top(from.row) + from.down;
    const width = size?.width ?? (to ? left(to.column) + to.right - x : 0);
    const height = size?.height ?? (to ? top(to.row) + to.down - y : 0);
    if (width < 1 || height < 1) continue; // its rows or columns are hidden
    (holder.pictures ??= []).push({
      data, type, width, height, left: x - left(holder.cells[0].column), top: y - top(holder.number),
    });
  }
}

function readSheet(sheet, theme, workbook) {
  const merges = (sheet.model.merges ?? []).map((range) => {
    const [, left, top, right, bottom] = /([A-Z]+)(\d+):([A-Z]+)(\d+)/.exec(range);
    return { top: +top, left: columnNumber(left), bottom: +bottom, right: columnNumber(right) };
  });

  // stop at the last row and column with a value, not at the last styled one
  let lastRow = 0;
  let lastColumn = 0;
  sheet.eachRow((row, r) => {
    row.eachCell((cell, c) => {
      if (cellText(cell.value) === '') return;
      lastRow = Math.max(lastRow, r);
      lastColumn = Math.max(lastColumn, c);
    });
  });
  for (const merge of merges) {
    if (merge.top <= lastRow) lastRow = Math.max(lastRow, merge.bottom);
    if (merge.left <= lastColumn) lastColumn = Math.max(lastColumn, merge.right);
  }

  const pictures = readPictures(sheet, workbook);
  for (const { from, to } of pictures) {
    lastRow = Math.max(lastRow, (to ?? from).row);
    lastColumn = Math.max(lastColumn, (to ?? from).column);
  }

  const columns = [];
  for (let c = 1; c <= lastColumn; c += 1) {
    const column = sheet.getColumn(c);
    if (!column.hidden) columns.push({ number: c, width: Math.round((column.width ?? 8.43) * 7 + 5) });
  }
  const numbers = [];
  for (let r = 1; r <= lastRow; r += 1) if (!sheet.getRow(r).hidden) numbers.push(r);

  // a merged range is drawn once, spanning only what is visible
  const spans = new Map(); // "row:column" of its first visible cell -> spans and source
  const covered = new Set();
  for (const merge of merges) {
    const rows = numbers.filter((r) => r >= merge.top && r <= merge.bottom);
    const cols = columns.map((c) => c.number).filter((c) => c >= merge.left && c <= merge.right);
    if (!rows.length || !cols.length) continue;
    for (const r of rows) for (const c of cols) covered.add(`${r}:${c}`);
    covered.delete(`${rows[0]}:${cols[0]}`);
    spans.set(`${rows[0]}:${cols[0]}`, { rowSpan: rows.length, colSpan: cols.length, top: merge.top, left: merge.left });
  }

  const rows = numbers.map((r) => {
    const row = sheet.getRow(r);
    const cells = [];
    columns.forEach(({ number: c }, i) => {
      if (covered.has(`${r}:${c}`)) return;
      const span = spans.get(`${r}:${c}`);
      const cell = span ? sheet.getCell(span.top, span.left) : row.getCell(c);
      const text = cellText(cell.value, cell.numFmt);
      const style = cellStyle(cell, theme);
      if (typeof cell.value === 'number' && !style.textAlign) style.textAlign = 'right';
      const wrap = !!cell.alignment?.wrapText || text.includes('\n');
      // like Excel, long text runs on into an empty neighbour
      const next = columns[i + 1];
      const spills = !wrap && !span && text && (!next || cellText(row.getCell(next.number).value) === '');
      cells.push({
        column: c,
        address: `${columnLetters(c)}${r}`,
        text,
        formula: cell.formula ? `=${cell.formula}` : '',
        style,
        wrap,
        spills,
        rowSpan: span?.rowSpan,
        colSpan: span?.colSpan,
      });
    });
    return { number: r, height: Math.round((row.height ?? 15) * 1.333), cells };
  });

  placePictures(pictures, rows, columns);
  return { name: sheet.name, hidden: sheet.state !== 'visible', columns, rows };
}

export async function readWorkbook(buffer) {
  const { default: ExcelJS } = await import('exceljs'); // large, so loaded on first use
  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.load(buffer);
  const theme = themeColors(workbook);
  // sheets are converted only when their tab is first shown
  return workbook.worksheets.map((sheet) => {
    let data;
    return { name: sheet.name, hidden: sheet.state !== 'visible', read: () => (data ??= readSheet(sheet, theme, workbook)) };
  });
}
