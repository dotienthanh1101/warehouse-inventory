import {PAGE_SIZE, pageInfo} from '../pagination.js';

export default function PageControls({label, total, page, onChange, disabled = false, showRange = true}) {
  const info = pageInfo(total, page);
  return <nav className="inventory-pagination" aria-label={`Phân trang ${label}`}>
    <span className="inventory-page-range">{showRange && `${info.total ? info.start + 1 : 0}–${info.end}/${info.total} · `}{PAGE_SIZE} mục/trang</span>
    <div className="inventory-page-buttons">
      <button type="button" className="secondary" disabled={disabled || info.page === 0} onClick={() => onChange(info.page - 1)}>Trước</button>
      <span aria-live="polite" aria-atomic="true">Trang {info.page + 1}/{info.pages}</span>
      <button type="button" className="secondary" disabled={disabled || info.page + 1 >= info.pages} onClick={() => onChange(info.page + 1)}>Sau</button>
    </div>
  </nav>;
}
