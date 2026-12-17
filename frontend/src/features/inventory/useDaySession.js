import {useRef, useState} from 'react';
import api from '../../shared/api/inventoryClient.js';

export function useDaySession({
    storageNamespace, setNewBoxesAccepted, setDuplicateCheck, setBoxDecisions,
}) {
  const LAST_DAY_KEY = `warehouse-last-day-v1:${storageNamespace}`;
  const [days, setDays] = useState([]);
  const [dayId, setDayId] = useState('');
  const [day, setDay] = useState(null);
  const [dayReport, setDayReport] = useState(null);
  const [today, setToday] = useState('');
  const [catalog, setCatalog] = useState([]);
  const [openingCounts, setOpeningCounts] = useState({});
  const [dayReady, setDayReady] = useState(false);
  const [coverageAccepted, setCoverageAccepted] = useState(false);
  const [emptyAccepted, setEmptyAccepted] = useState(false);
  const [dayCloseAccepted, setDayCloseAccepted] = useState(false);
  const [sessions, setSessions] = useState([]);
  const [sessionId, setSessionId] = useState('');
  const [sessionName, setSessionName] = useState('');
  const daySetupRef = useRef(null);
  const [sessionData, setSessionData] = useState(null);
  const [sessionError, setSessionError] = useState('');
  async function fetchSession(id, strict = false) {
    setSessionId(id); setSessionData(null); setSessionError('');
    setNewBoxesAccepted(false); setCoverageAccepted(false); setEmptyAccepted(false);
    setDuplicateCheck(null); setBoxDecisions({});
    if (!id) return;
    try {
      const data = await api(`/api/inventory/sessions/${id}/reconciliation`);
      setSessionData({ ...data, total_boxes: data.recorded_total_boxes });
      if (data.day_status !== 'open') {
        setDay((current) => current?.day_id === data.day_id ? { ...current, status: data.day_status } : current);
      }
      return data;
    } catch (err) {
      setSessionError(err.message);
      if (strict) throw err;
    }
  }

  async function loadDay(id, preferredSession = '') {
    setDayReady(false); setDayId(id); setDay(null); setDayReport(null);
    setSessions([]); setSessionData(null); setSessionId(''); setSessionError('');
    setDayCloseAccepted(false); setCoverageAccepted(false); setEmptyAccepted(false);
    if (!id) { setDayReady(true); return; }
    const [detail, listing] = await Promise.all([
      api(`/api/inventory/days/${id}`), api(`/api/inventory/days/${id}/sessions`),
    ]);
    setDay(detail); setSessions(listing.sessions);
    try { localStorage.setItem(LAST_DAY_KEY, id); } catch { /* lưu tùy chọn */ }
    const selected = listing.sessions.find((v) => v.session_id === preferredSession)
      || listing.sessions.find((v) => v.status === 'open') || listing.sessions.at(-1);
    if (selected) await fetchSession(selected.session_id, true);
    if (detail.status === 'closed') setDayReport(await api(`/api/inventory/days/${id}/report`));
    setDayReady(true);
  }

  async function loadDays(preferredDay = '', preferredSession = '') {
    setDayReady(false);
    const data = await api('/api/inventory/days');
    setDays(data.days); setToday(data.business_date_today); setCatalog(data.catalog);
    setOpeningCounts((current) => Object.fromEntries(data.catalog.map((p) => [p.marker_id, current[p.marker_id] ?? '0'])));
    let remembered = '';
    try { remembered = localStorage.getItem(LAST_DAY_KEY) || ''; } catch { /* không bắt buộc */ }
    const selected = data.days.find((v) => v.day_id === preferredDay)
      || data.days.find((v) => v.status === 'open')
      || data.days.find((v) => v.day_id === remembered) || data.days[0];
    await loadDay(selected?.day_id || '', preferredSession);
  }

  return {
    days, dayId, day, setDay, dayReport, setDayReport, today, catalog, setCatalog,
    openingCounts, setOpeningCounts, dayReady, setDayReady, coverageAccepted,
    setCoverageAccepted, emptyAccepted, setEmptyAccepted, dayCloseAccepted,
    setDayCloseAccepted, sessions, sessionId, setSessionId, sessionName, setSessionName,
    daySetupRef, sessionData, setSessionData, sessionError, setSessionError, fetchSession,
    loadDay, loadDays,
  };
}
