import Icon from '../../shared/ui/Icon.jsx';
import {sessionMetrics} from '../../shared/workspaceUi.js';
export function MetricCards({items, label='Số liệu phiên đang chọn'}) {
  return <div className="workspace-metrics" role="group" aria-label={label}>
    {items.map(item => <article key={item.label} className={'surface workspace-metric metric-'+item.icon+' '+(item.tone || '')}>
      <span className="workspace-metric-icon"><Icon name={item.icon} size={19}/></span>
      <span className="workspace-metric-label">{item.label}</span>
      <strong>{typeof item.value === 'number'?new Intl.NumberFormat('vi-VN').format(item.value):item.value}</strong>
      <small>{item.note}</small>
    </article>)}
  </div>;
}

export default function WorkspaceSummary({session,ready,review,recorded,pending,onReview}) {
  const belongs = Boolean(session && review?.session_id === session.session_id);
  const draft = belongs && !recorded;
  return <>
    {draft && <div className={'workspace-attention '+(pending?'warn':'')}>
      <Icon name={pending?'warning':'info'} size={19}/>
      <div><strong>{pending?`${pending} kiện cần kiểm tra`:'Có bản nháp chưa ghi'}</strong>
        <span>Trong ảnh đang mở của phiên này</span></div>
      <button type="button" className="text-button" onClick={onReview}>Kiểm tra ảnh <Icon name="arrow" size={16}/></button>
    </div>}
    <MetricCards items={[...sessionMetrics(session,ready),{
      icon:'scan',label:'Cần kiểm tra ảnh',value:belongs?(recorded?0:pending):'—',
      note:belongs?'Chỉ tính ảnh đang mở':'Chưa mở ảnh của phiên này',tone:draft&&pending?'warn':''
    }]}/>
  </>;
}
