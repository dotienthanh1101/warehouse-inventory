import {useEffect,useId,useState} from 'react';
import Icon from '../../shared/ui/Icon.jsx';
import {displayDate} from '../../shared/workspaceUi.js';
import {readWeeklyStock,stockAxis} from './weeklyStock.js';

const number = value => new Intl.NumberFormat('vi-VN').format(value);
const compact = value => new Intl.NumberFormat('vi-VN',{notation:value>=10000?'compact':'standard',maximumFractionDigits:1}).format(value);
const status = {closed:'Đã chốt ngày',open:'Chưa chốt',missing:'Chưa kiểm kê',error:'Lỗi dữ liệu'};

export default function WeeklyStockChart({namespace,active=true,refreshToken,children}) {
  const id = useId(),[epoch,setEpoch] = useState(0),[selected,setSelected] = useState('');
  const [state,setState] = useState({namespace:'',data:null,loading:false,error:''});
  useEffect(() => {
    if (!active || !namespace) return;
    const controller = new AbortController();
    setState({namespace,data:null,loading:true,error:''});
    readWeeklyStock(controller.signal).then(data => {
      if (!controller.signal.aborted) setState({namespace,data,loading:false,error:''});
    }).catch(error => {
      if (!controller.signal.aborted) setState({namespace,data:null,loading:false,error:'Chưa tải được tồn cuối ngày. Bấm Làm mới biểu đồ để thử lại.'});
    });
    return () => controller.abort();
  },[namespace,active,refreshToken,epoch]);
  useEffect(() => {
    if (!active) return;
    const refresh = () => setEpoch(n => n+1);
    window.addEventListener('focus',refresh);
    return () => window.removeEventListener('focus',refresh);
  },[active]);
  const current = state.namespace === namespace ? state : {data:null,loading:true,error:''};
  const rows = current.data?.rows || [],axis = stockAxis(rows.map(row => row.total));
  const focused = rows.find(row => row.date === selected) || rows.at(-1);
  const failures = rows.filter(row => row.state === 'error').length;
  return <section className="surface dashboard-chart weekly-stock" aria-labelledby={id+'-title'}>
    <div className="card-title"><div><p className="eyebrow">TỒN KHO TOÀN KHO</p><h2 id={id+'-title'}>Tồn cuối ngày · 7 ngày gần nhất</h2></div><span className="icon-tile"><Icon name="chart"/></span></div>
    {children}
    <div className="weekly-stock-toolbar"><p className="muted">{rows.length ? `${displayDate(rows[0].date)} – ${displayDate(rows[6].date)}` : 'Theo ngày hiện tại của máy chủ'} · Đơn vị: kiện</p><button type="button" className="text-button" disabled={current.loading} onClick={() => setEpoch(n => n+1)} aria-label="Làm mới biểu đồ tồn cuối ngày"><Icon name="refresh" size={15}/> Làm mới</button></div>
    {current.loading ? <p role="status" className="weekly-stock-placeholder">Đang tải tồn cuối ngày…</p>
      : current.error ? <p role="alert" className="weekly-stock-placeholder">{current.error}</p>
      : <>
        <div className="weekly-stock-plot" role="group" aria-label="Biểu đồ cột tồn cuối ngày">
          <span className="weekly-stock-unit" aria-hidden="true">Kiện</span>
          <div className="weekly-stock-grid" aria-hidden="true">{axis.ticks.map(tick => <div key={tick} style={{bottom:100*tick/axis.max+'%'}}><span>{compact(tick)}</span></div>)}</div>
          <div className="weekly-stock-columns">{rows.map(row => <button type="button" key={row.date} className={'weekly-stock-column '+row.state} aria-pressed={focused?.date === row.date} aria-label={`${displayDate(row.date)}: ${row.total === null ? status[row.state] : number(row.total)+' kiện · Đã chốt ngày'}`} title={`${displayDate(row.date)}: ${row.total === null ? status[row.state] : number(row.total)+' kiện'}`} onClick={() => setSelected(row.date)}>
            <span className="weekly-stock-bar-area" aria-hidden="true"><span className="weekly-stock-bar" style={{height:row.total === null ? '0%' : 100*row.total/axis.max+'%'}}><span className="weekly-stock-value">{row.total === null ? '—' : compact(row.total)}</span></span></span>
            <span className="weekly-stock-date">{row.date.slice(8,10)}/{row.date.slice(5,7)}</span>
            <span className="weekly-stock-day-state">{row.date === current.data.today ? 'Hôm nay' : row.state === 'closed' ? 'Đã chốt' : status[row.state]}</span>
          </button>)}</div>
        </div>
        {focused && <p className="weekly-stock-detail" role="status">{displayDate(focused.date)} · <strong>{focused.total === null ? status[focused.state] : number(focused.total)+' kiện'}</strong>{focused.total !== null ? ' · Tồn cuối ngày đã chốt' : ''}</p>}
        {failures > 0 && <p role="alert" className="form-note">{failures} ngày chưa đọc được báo cáo hợp lệ. Bấm Làm mới biểu đồ để thử lại.</p>}
        {!rows.some(row => row.state === 'closed') && !failures && <p className="form-note">Chưa có ngày đã chốt trong khoảng này.</p>}
      </>}
    <p className="form-note weekly-stock-note">Hôm nay và 6 ngày trước. Chỉ hiển thị tồn cuối ngày đã chốt; dấu — là chưa có số liệu, khác với 0 kiện.</p>
  </section>;
}
