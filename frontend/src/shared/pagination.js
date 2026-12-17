// UI paging only. Counts, decisions and exports always use the original arrays.
export const PAGE_SIZE = 10;
export function pageInfo(total, requestedPage = 0) {
  const count = Number.isFinite(total) ? Math.max(0, Math.floor(total)) : 0;
  const pages = Math.max(1, Math.ceil(count / PAGE_SIZE));
  const page = Math.max(0, Math.min(pages - 1, Number.isFinite(requestedPage) ? Math.floor(requestedPage) : 0));
  return {page, pages, total:count, start:page * PAGE_SIZE, end:Math.min(count, (page + 1) * PAGE_SIZE)};
}
