import {useEffect,useState} from 'react';
import PageControls from './PageControls.jsx';
import {pageInfo} from '../pagination.js';
export default function StockTable({ items, daily = false, onTrace, pending = false }) {
  const [page, setPage] = useState(0);
  const paging = pageInfo(items.length, page);
  useEffect(() => { setPage(current => Math.min(current, paging.pages - 1)); }, [paging.pages]);
  const visibleItems = items.slice(paging.start, paging.end);
  const cell = { padding: 10, borderBottom: '1px solid #dbe2ea', textAlign: 'left' };
  return <><div className="stock-table-wrap" style={{ overflowX: 'auto' }}><table style={{ width: '100%', borderCollapse: 'collapse' }}>
    <thead><tr>{['Loại hàng', daily ? 'Tồn đầu ngày' : 'Mốc trước', daily ? 'Tồn cuối' : 'Đã ghi nhận', ...(!pending ? ['Tăng', 'Giảm'] : [])].map((t) => <th key={t} style={cell}>{t}</th>)}{onTrace && <th style={cell}>Nguồn số liệu</th>}</tr></thead>
    <tbody>{visibleItems.map((item) => <tr key={item.marker_id}>
      <td style={cell}><span className="stock-product-name">{item.product_name}</span><span className="stock-marker-id">ID {item.marker_id}</span></td>
      <td style={cell}>{daily ? item.opening_quantity : item.reference_quantity}</td>
      <td style={cell}>{daily ? item.closing_quantity : item.recorded_quantity}</td>
      {!pending && <><td style={cell}>{(daily ? item.total_increase : item.increase) ?? 'Chưa chốt'}</td>
      <td style={cell}>{(daily ? item.total_decrease : item.decrease) ?? 'Chưa chốt'}</td></>}
      {onTrace && <td style={cell}><button type="button" className="secondary" onClick={() => onTrace(item.marker_id)}>Xem nguồn</button></td>}
    </tr>)}</tbody>
  </table></div><PageControls label={daily ? 'báo cáo ngày' : 'đối soát phiên'} total={items.length} page={paging.page} onChange={setPage}/></>;
}

// Pull one frame at a time: fetch -> decode -> display -> next request.
// No growing MJPEG download queue in the browser.
