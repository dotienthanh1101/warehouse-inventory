import Icon from '../../shared/ui/Icon.jsx';
import WeeklyStockChart from './WeeklyStockChart.jsx';
import WorkspaceSummary from './WorkspaceSummary.jsx';
import {displayDate} from '../../shared/workspaceUi.js';
import {PreviousDayComparison} from '../sessions/SessionInsights.jsx';
export default function WarehouseDashboard({profile,day,session,days,pending,camera,review,recorded,dayReady,insights,onNavigate,active=true}){
 return <section className="dashboard-page">
  <div className="workspace-page-heading"><div><h1>Tổng quan kho</h1><p>{profile?.warehouse?.name || 'Kho của bạn'} · {displayDate(day?.business_date)}</p></div><div className="workspace-camera-status"><Icon name="camera" size={17}/><span>Camera: {camera?.ready?'Đã kết nối':'Chưa kết nối'}</span><span className={'workspace-session-pill '+(camera?.ready?'good':'neutral')}>{camera?.ready?'Có tín hiệu':'Chưa có tín hiệu'}</span></div></div>
  <WorkspaceSummary session={session} ready={dayReady} review={review} recorded={recorded} pending={pending} onReview={()=>onNavigate('review')}/>
    <div className="dashboard-grid"><WeeklyStockChart namespace={profile?.warehouse?.warehouse_id} active={active} refreshToken={days}>{insights&&<PreviousDayComparison insights={insights}/>}</WeeklyStockChart><section className="surface workflow-card"><div className="card-title"><h2>Tiếp tục công việc</h2><Icon name="list"/></div><p className="muted">{session?.name||'Chưa chọn phiên kiểm kê.'}</p>
   {[['session','01','Ngày & phiên','Chọn mốc kiểm kê và phạm vi kho'],['camera','02','Thu nhận ảnh','Kết nối camera và chụp một ảnh'],['review','03','Kiểm tra kết quả','Hiệu chỉnh và đối chiếu trước khi ghi'],['report','04','Báo cáo ngày','Xem số liệu, xác nhận và chốt ngày']].map(([tab,n,title,subtitle])=><button className="workflow-link" key={tab} onClick={()=>onNavigate(tab)}><span>{n}</span><div><strong>{title}</strong><small>{subtitle}</small></div><Icon name="arrow" size={17}/></button>)}
  </section></div>
  <section className="surface recent-days"><div className="card-title"><h2>Ngày kiểm kê gần đây</h2><button className="text-button" onClick={()=>onNavigate('report')}>Xem báo cáo <Icon name="arrow" size={17}/></button></div>
   {days.length?<div className="recent-day-grid">{days.slice(0,4).map(d=><div key={d.day_id}><span className="icon-tile"><Icon name="chart"/></span><div><strong>{displayDate(d.business_date)}</strong><span className={'status-chip '+(d.status==='closed'?'resolved':'open')}>{d.status==='closed'?'Đã chốt':'Đang mở'}</span></div></div>)}</div>:<p className="muted">Kho chưa có ngày kiểm kê. Bắt đầu bằng việc mở ngày và tạo phiên.</p>}
  </section>
 </section>;
}

