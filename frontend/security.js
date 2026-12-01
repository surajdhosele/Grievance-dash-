(function exposeJansevaSecurity(root) {
  'use strict';

  const MAX_IMPORT_BYTES = 5 * 1024 * 1024;
  const MAX_IMPORT_ROWS = 5_000;
  const REQUIRED_COLUMNS = ['complaint_id', 'district', 'department', 'category', 'status', 'text'];
  const STATUS_VALUES = new Set(['Pending', 'Resolved', 'Reopened']);
  const PRIORITY_VALUES = new Set(['Low', 'Medium', 'High']);
  const CONTACT_PATTERN = /[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b(?:\+?\d[\d ()-]{8,}\d)\b/g;

  function escapeHTML(value) {
    return String(value ?? '').replace(/[&<>"']/g, (char) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[char]);
  }

  function redactSensitiveText(value) {
    return String(value ?? '').replace(CONTACT_PATTERN, '[REDACTED]');
  }

  function parseCSV(text) {
    if (typeof text !== 'string') throw new Error('CSV content must be text');
    if (new TextEncoder().encode(text).byteLength > MAX_IMPORT_BYTES) throw new Error('CSV file must be 5 MB or smaller.');
    text = text.replace(/^\uFEFF/, '');

    const rows = [];
    let row = [];
    let field = '';
    let quoted = false;
    for (let i = 0; i < text.length; i += 1) {
      const char = text[i];
      if (quoted) {
        if (char === '"' && text[i + 1] === '"') {
          field += '"';
          i += 1;
        } else if (char === '"') {
          quoted = false;
        } else {
          field += char;
        }
      } else if (char === '"') {
        if (field.length) throw new Error('CSV contains a quote in an unquoted field.');
        quoted = true;
      } else if (char === ',') {
        row.push(field);
        field = '';
      } else if (char === '\n' || char === '\r') {
        if (char === '\r' && text[i + 1] === '\n') i += 1;
        row.push(field);
        if (row.some((cell) => cell.trim() !== '')) {
          rows.push(row);
          if (rows.length > MAX_IMPORT_ROWS + 1) throw new Error('CSV is limited to 5,000 records.');
        }
        row = [];
        field = '';
      } else {
        field += char;
      }
    }
    if (quoted) throw new Error('CSV contains an unclosed quoted field.');
    row.push(field);
    if (row.some((cell) => cell.trim() !== '')) rows.push(row);
    if (rows.length > MAX_IMPORT_ROWS + 1) throw new Error('CSV is limited to 5,000 records.');
    return rows;
  }

  function parseComplaintCSV(text, existingIds = []) {
    const rows = parseCSV(text);
    const headers = (rows.shift() || []).map((cell) => cell.trim().toLowerCase());
    if (!headers.length || headers.length > 32 || headers.some((header) => !header) || new Set(headers).size !== headers.length) {
      throw new Error('CSV column names must be present, unique, and limited to 32 columns.');
    }
    const missing = REQUIRED_COLUMNS.filter((name) => !headers.includes(name));
    if (missing.length) throw new Error(`Missing required columns: ${missing.join(', ')}`);

    const seen = new Set(existingIds.map(String));
    const added = [];
    for (const [index, cells] of rows.entries()) {
      if (cells.length !== headers.length) throw new Error(`CSV row ${index + 2} has a different number of columns.`);
      const value = Object.fromEntries(headers.map((header, position) => [header, cells[position].trim()]));
      for (const name of REQUIRED_COLUMNS) {
        if (!value[name]) throw new Error('Required complaint fields cannot be empty.');
      }
      const limits = { complaint_id: 40, district: 80, department: 100, category: 120, text: 10_000 };
      for (const [name, limit] of Object.entries(limits)) {
        if (value[name].length > limit) throw new Error(`${name} must be ${limit} characters or fewer.`);
      }
      if (!STATUS_VALUES.has(value.status)) throw new Error('Status must be Pending, Resolved, or Reopened.');
      const priority = value.priority || 'Medium';
      if (!PRIORITY_VALUES.has(priority)) throw new Error('Priority must be Low, Medium, or High.');
      const createdAt = value.created_at || new Date().toISOString().slice(0, 10);
      const parsedDate = new Date(`${createdAt}T00:00:00Z`);
      if (!/^\d{4}-\d{2}-\d{2}$/.test(createdAt) || Number.isNaN(parsedDate.valueOf()) || parsedDate.toISOString().slice(0, 10) !== createdAt) {
        throw new Error('created_at must use a valid YYYY-MM-DD date.');
      }
      for (const [name, limit] of Object.entries({ area: 120, language: 20 })) {
        if ((value[name] || '').length > limit) throw new Error(`${name} must be ${limit} characters or fewer.`);
      }
      if (seen.has(value.complaint_id)) continue;
      seen.add(value.complaint_id);
      added.push({
        id: value.complaint_id,
        date: createdAt,
        district: value.district,
        department: value.department,
        category: value.category,
        status: value.status,
        repeat: /^(true|1|yes)$/i.test(value.repeat || ''),
        area: redactSensitiveText(value.area || 'Aggregated area'),
        text: redactSensitiveText(value.text),
        language: value.language || 'Unknown',
        priority
      });
    }
    return added;
  }

  function csvCell(value) {
    let text = String(value ?? '');
    if (/^[\s]*[=+\-@]/.test(text)) text = `'${text}`;
    return `"${text.replace(/"/g, '""')}"`;
  }

  root.JansevaSecurity = Object.freeze({
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    escapeHTML,
    redactSensitiveText,
    parseCSV,
    parseComplaintCSV,
    csvCell
  });
})(window);
