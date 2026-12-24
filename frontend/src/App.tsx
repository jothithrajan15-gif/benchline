import { FormEvent, createContext, useContext, useEffect, useMemo, useState } from 'react';
import { Link, Navigate, Route, Routes, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  Activity, ArrowDownRight, ArrowLeft, ArrowRight, ArrowUpRight, Bell, Boxes, Check, CheckCircle2,
  ChevronDown, ChevronRight, CircleHelp, ClipboardList, Clock3, Download, ExternalLink, FileText,
  Hammer, HardHat, LayoutDashboard, LogOut, Menu, Package, Plus, Radio, RefreshCw, Search,
  Settings, ShieldCheck, Sparkles, Users, Wrench, X, Zap,
} from 'lucide-react';
import { api, ApiError, wsUrl } from './lib/api';

type User = { id: string; email: string; name: string; memberships?: {event_id: string; role: string}[] };
type EventRow = { id: string; name: string; venue: string; status: string; join_code: string; role?: string; tickets_count?: number; capacity?: number };
type Ticket = { id: string; ticket_number: string; visitor_name: string; item_name: string; category: string; issue: string; priority: string; status: string; version: number; assigned_technician_id?: string | null; assigned_technician?: string | null; created_at: string; updated_at: string };
type Toast = { message: string; kind?: 'success' | 'error' };

const AppContext = createContext<{ user: User | null; setUser: (u: User | null) => void; toast: (t: Toast) => void; refreshUser: () => Promise<void> }>({ user: null, setUser: () => {}, toast: () => {}, refreshUser: async () => {} });
const useApp = () => useContext(AppContext);

function subscribeLive(path: string, onMessage: () => void): () => void {
  let stopped = false;
  let socket: WebSocket | null = null;
  let retryTimer = 0;
  let heartbeatTimer = 0;
  let retryDelay = 600;
  const connect = () => {
    if (stopped) return;
    socket = new WebSocket(wsUrl(path));
    socket.onopen = () => {
      retryDelay = 600;
      window.clearInterval(heartbeatTimer);
      heartbeatTimer = window.setInterval(() => {
        if (socket?.readyState === WebSocket.OPEN) socket.send('ping');
      }, 25000);
    };
    socket.onmessage = () => onMessage();
    socket.onerror = () => socket?.close();
    socket.onclose = () => {
      window.clearInterval(heartbeatTimer);
      if (!stopped) {
        retryTimer = window.setTimeout(connect, retryDelay);
        retryDelay = Math.min(retryDelay * 2, 15000);
      }
    };
  };
  connect();
  return () => {
    stopped = true;
    window.clearTimeout(retryTimer);
    window.clearInterval(heartbeatTimer);
    socket?.close();
  };
}

const statusLabels: Record<string, string> = {
  submitted: 'Submitted', triaged: 'Triaged', queued: 'On the queue', claimed: 'Claimed', diagnosing: 'Diagnosing',
  repairing: 'Repairing', waiting_for_parts: 'Waiting for parts', ready_for_pickup: 'Ready for pickup',
  collected: 'Collected', not_repairable: 'Not repairable', cancelled: 'Cancelled',
};
const statusClass: Record<string, string> = {
  submitted: 'status-neutral', triaged: 'status-blue', queued: 'status-blue', claimed: 'status-violet', diagnosing: 'status-violet',
  repairing: 'status-orange', waiting_for_parts: 'status-yellow', ready_for_pickup: 'status-green', collected: 'status-green',
  not_repairable: 'status-red', cancelled: 'status-neutral',
};

function App() {
  const [user, setUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [toastState, setToastState] = useState<Toast | null>(null);
  const [offline, setOffline] = useState(!navigator.onLine);
  const toast = (item: Toast) => { setToastState(item); window.setTimeout(() => setToastState(null), 3400); };
  const refreshUser = async () => {
    try { const data = await api<User>('/auth/me'); setUser(data); }
    catch { setUser(null); }
  };
  useEffect(() => { refreshUser().finally(() => setAuthLoading(false)); }, []);
  useEffect(() => {
    const online = () => setOffline(false); const off = () => setOffline(true);
    window.addEventListener('online', online); window.addEventListener('offline', off);
    return () => { window.removeEventListener('online', online); window.removeEventListener('offline', off); };
  }, []);
  const context = useMemo(() => ({ user, setUser, toast, refreshUser }), [user]);
  if (authLoading) return <div className="boot-screen"><div className="brand-lockup"><span className="brand-mark">B</span><span>BENCHLINE</span></div><div className="loader-line"/><p>Opening the workshop…</p></div>;
  return <AppContext.Provider value={context}>
    {offline && <div className="offline-banner"><Radio size={14}/> You're offline. Changes may not sync until you're reconnected.</div>}
    <Routes>
      <Route path="/" element={user ? <Navigate to="/app" replace/> : <Landing/>}/>
      <Route path="/login" element={user ? <Navigate to="/app" replace/> : <AuthPage/>}/>
      <Route path="/e/:joinCode" element={<PublicEvent/>}/>
      <Route path="/track/:ticketNumber" element={<VisitorTracking/>}/>
      <Route path="/accept-invite" element={<AcceptInvite/>}/>
      <Route path="/app" element={<Protected><Dashboard/></Protected>}/>
      <Route path="/app/events/:eventId" element={<Protected><EventWorkspace/></Protected>}/>
      <Route path="/app/events/:eventId/report" element={<Protected><EventReport/></Protected>}/>
      <Route path="/app/bench" element={<Protected><TechnicianBench/></Protected>}/>
      <Route path="*" element={<NotFound/>}/>
    </Routes>
    {toastState && <div role="status" className={`toast ${toastState.kind || ''}`}>{toastState.kind === 'error' ? <X size={16}/> : <CheckCircle2 size={16}/>} {toastState.message}</div>}
  </AppContext.Provider>;
}

function Protected({ children }: { children: React.ReactNode }) {
  const { user } = useApp();
  return user ? <>{children}</> : <Navigate to="/login" replace/>;
}

function Mark({ small = false }: { small?: boolean }) {
  return <span className={`brand-mark ${small ? 'small' : ''}`}>B</span>;
}

function PublicHeader() {
  return <header className="public-header"><Link to="/" className="brand-lockup"><Mark/><span>BENCHLINE</span></Link><div className="public-actions"><a href="#how-it-works">How it works</a><Link to="/login" className="button button-dark button-small">Staff sign in <ArrowUpRight size={14}/></Link></div></header>;
}

function Landing() {
  const [showDemo, setShowDemo] = useState(false);
  const [demoCredentials, setDemoCredentials] = useState<any>(null);
  const [demoBusy, setDemoBusy] = useState(false);
  const { toast } = useApp();
  const navigate = useNavigate();
  const runDemo = async () => {
    setDemoBusy(true);
    try { const data = await api<any>('/demo/seed', { method: 'POST' }); setDemoCredentials(data); setShowDemo(true); }
    catch (e) { toast({ message: (e as Error).message, kind: 'error' }); }
    finally { setDemoBusy(false); }
  };
  const goDemo = () => navigate(`/e/${demoCredentials.join_code}`);
  return <div className="landing-page"><PublicHeader/>
    <main>
      <section className="landing-hero wrap">
        <div className="hero-copy"><div className="eyebrow"><span className="eyebrow-dot"/> THE REPAIR CAFÉ OPERATING SYSTEM</div>
          <h1>GOOD THINGS<br/><span>DESERVE</span><br/>A SECOND LIFE.</h1>
          <p>One live workspace for every repair, every bench and every pair of helping hands. Less queue confusion. More things fixed.</p>
          <div className="hero-ctas"><Link to="/login" className="button button-orange">Open your workshop <ArrowUpRight size={16}/></Link><button className="button button-outline" onClick={runDemo} disabled={demoBusy}><Sparkles size={15}/>{demoBusy ? 'Setting up demo…' : 'Explore demo data'}</button></div>
          <div className="hero-proof"><span><Check size={14}/> No visitor account needed</span><span><Check size={14}/> Live repair tracking</span><span><Check size={14}/> Free, open stack</span></div>
        </div>
        <div className="hero-board" aria-label="Illustration of the live repair queue"><div className="board-top"><span>WORKSHOP / LIVE VIEW</span><span className="live-pill"><i/> LIVE</span></div><div className="board-head"><div><small>SATURDAY REPAIR CAFÉ</small><h2>Today's benchline</h2></div><span className="board-date">09:42 AM<br/>SAT / 18</span></div>
          <div className="board-metrics"><div><strong>18</strong><span>IN THE QUEUE</span></div><div><strong>06</strong><span>ON THE BENCH</span></div><div><strong>12</strong><span>FIXED TODAY</span></div></div>
          <div className="mini-queue"><div className="mini-queue-label">REPAIR FLOOR <span>ASSIGNMENTS</span></div>
            <div className="mini-row"><span className="item-icon lamp">◒</span><div><b>Desk lamp</b><small>BEN-0042 · Maya C.</small></div><span className="status status-blue">Queued</span></div>
            <div className="mini-row"><span className="item-icon speaker">◖</span><div><b>Bluetooth speaker</b><small>BEN-0041 · Noah W.</small></div><span className="status status-orange">Repairing</span></div>
            <div className="mini-row"><span className="item-icon bike">↗</span><div><b>City bicycle</b><small>BEN-0040 · Priya S.</small></div><span className="status status-green">Ready</span></div>
          </div><div className="board-footer"><span><i/> 4 technicians online</span><span>SYNCED JUST NOW <Activity size={13}/></span></div>
        </div>
      </section>
      <section className="value-strip"><div className="wrap value-inner"><b>BUILT FOR REAL-WORLD REPAIR DAYS.</b><span>01 / REGISTER</span><ArrowRight size={15}/><span>02 / ASSIGN</span><ArrowRight size={15}/><span>03 / REPAIR</span><ArrowRight size={15}/><span>04 / RETURN</span></div></section>
      <section id="how-it-works" className="how-section wrap"><div className="section-intro"><div className="eyebrow">ONE SHARED WORKSPACE</div><h2>EVERYONE KNOWS<br/><span>WHAT HAPPENS NEXT.</span></h2><p>Visitors get a private tracking link. Technicians get a focused bench. Organisers get the whole floor at a glance.</p></div><div className="role-grid"><article><span className="role-number">01 / ORGANISER</span><div className="role-symbol orange-symbol"><LayoutDashboard/></div><h3>Run the floor.</h3><p>Open an event, manage the queue, invite technicians and see repairs move in real time.</p><Link to="/login">Organiser access <ArrowUpRight size={14}/></Link></article><article><span className="role-number">02 / TECHNICIAN</span><div className="role-symbol blue-symbol"><Wrench/></div><h3>Own your bench.</h3><p>Claim one repair at a time, record what you find and keep visitors informed.</p><Link to="/login">Technician access <ArrowUpRight size={14}/></Link></article><article><span className="role-number">03 / VISITOR</span><div className="role-symbol lime-symbol"><ClipboardList/></div><h3>Stay in the loop.</h3><p>Register in under a minute. Follow the repair without creating an account.</p><a href="#visitor-note">See visitor flow <ArrowDownRight size={14}/></a></article></div></section>
      <section className="impact-band"><div className="wrap impact-inner"><div><div className="eyebrow">AFTER THE LAST BENCH CLOSES</div><h2>COUNT WHAT<br/><span>STAYED IN USE.</span></h2></div><div className="impact-copy"><p>Turn every completed repair into a useful event record. See what was fixed, what needs parts and where volunteer time went.</p><ul><li><CheckCircle2/> Repair outcomes by category</li><li><CheckCircle2/> Technician workload and activity</li><li><CheckCircle2/> Downloadable event records</li></ul></div><div className="impact-stamp">REPAIR<br/><b>MORE.</b><br/>WASTE LESS.</div></div></section>
      <section id="visitor-note" className="visitor-note wrap"><div><div className="eyebrow">BRING THE BROKEN THING</div><h2>YOUR TICKET.<br/><span>YOUR TIMELINE.</span></h2></div><p>Every visitor receives a private tracking link. No password, app install or account to remember. Just a clear view of what happens to the item they brought in.</p><Link to="/login" className="button button-dark">Set up a repair event <ArrowUpRight size={15}/></Link></section>
    </main>
    <footer className="public-footer wrap"><Link to="/" className="brand-lockup"><Mark small/><span>BENCHLINE</span></Link><span>EVERY REPAIR HAS A PLACE. EVERY ITEM HAS A STORY.</span><span>BUILT FOR COMMUNITY REPAIR.</span></footer>
    {showDemo && demoCredentials && <div className="modal-backdrop" role="presentation"><div className="modal demo-modal" role="dialog" aria-modal="true" aria-labelledby="demo-title"><button className="icon-button modal-close" onClick={() => setShowDemo(false)} aria-label="Close"><X/></button><div className="modal-kicker"><Sparkles size={15}/> SAMPLE WORKSHOP READY</div><h2 id="demo-title">Take a look around.</h2><p>We created sample tickets, two technicians and a parts shelf. Visit the public event or sign in as a staff member.</p><div className="demo-access"><div><small>ORGANISER</small><b>{demoCredentials.organiser.email}</b><code>{demoCredentials.organiser.password}</code></div><div><small>TECHNICIAN</small><b>{demoCredentials.technicians[0].email}</b><code>{demoCredentials.technicians[0].password}</code></div></div><div className="modal-actions"><button className="button button-orange" onClick={goDemo}>Open visitor event <ArrowUpRight size={15}/></button><button className="button button-outline" onClick={() => { setShowDemo(false); navigate('/login'); }}>Open staff dashboard</button></div><small className="muted">Demo accounts are for local evaluation only. Never enable demo seeding in a public production deployment.</small></div></div>}
  </div>;
}

function AuthPage() {
  const [mode, setMode] = useState<'login'|'register'>('login');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [fields, setFields] = useState({ name: '', email: '', password: '' });
  const { setUser, toast } = useApp(); const navigate = useNavigate();
  const submit = async (e: FormEvent) => { e.preventDefault(); setError(''); setBusy(true);
    try {
      const user = await api<User>(`/auth/${mode === 'login' ? 'login' : 'register'}`, { method: 'POST', body: JSON.stringify(fields) });
      setUser(user); toast({ message: mode === 'login' ? 'Welcome back.' : 'Your organiser account is ready.', kind: 'success' }); navigate('/app');
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return <div className="auth-screen"><Link to="/" className="brand-lockup"><Mark/><span>BENCHLINE</span></Link><div className="auth-card"><div className="eyebrow">STAFF WORKSPACE</div><h1>{mode === 'login' ? 'BACK TO THE BENCH.' : 'START A WORKSHOP.'}</h1><p>{mode === 'login' ? 'Sign in to keep your repair floor moving.' : 'Create an organiser account to open your first repair event.'}</p><form onSubmit={submit} className="form-stack">{mode === 'register' && <label>Your name<input required minLength={2} maxLength={100} autoComplete="name" value={fields.name} onChange={e=>setFields({...fields,name:e.target.value})} placeholder="Alex Morgan"/></label>}<label>Email address<input required type="email" autoComplete="email" value={fields.email} onChange={e=>setFields({...fields,email:e.target.value})} placeholder="you@example.com"/></label><label>Password<input required type="password" minLength={mode === 'register' ? 12 : 1} maxLength={128} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={fields.password} onChange={e=>setFields({...fields,password:e.target.value})} placeholder={mode === 'register' ? 'At least 12 characters' : 'Your password'}/></label>{error && <div className="form-error" role="alert">{error}</div>}<button className="button button-orange button-full" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create organiser account'} <ArrowRight size={15}/></button></form><div className="auth-switch">{mode === 'login' ? "New to BENCHLINE?" : 'Already have an account?'} <button onClick={()=>{setMode(mode === 'login' ? 'register' : 'login');setError('');}}>{mode === 'login' ? 'Create an account' : 'Sign in'}</button></div><div className="auth-safe"><ShieldCheck size={15}/> Staff sessions are protected with HTTP-only cookies.</div></div><Link to="/" className="back-home"><ArrowLeft size={14}/> Back to BENCHLINE</Link></div>;
}

function AppShell({ children, title, eyebrow, active }: { children: React.ReactNode; title: string; eyebrow: string; active: string }) {
  const { user, setUser, toast } = useApp(); const navigate = useNavigate(); const [navOpen, setNavOpen] = useState(false);
  const logout = async () => { try { await api('/auth/logout',{method:'POST'}); } catch {} setUser(null); toast({message:'Signed out.'}); navigate('/'); };
  return <div className="app-shell"><aside className={`sidebar ${navOpen ? 'sidebar-open' : ''}`}><Link to="/app" className="brand-lockup"><Mark/><span>BENCHLINE</span></Link><div className="side-label">WORKSPACE</div><nav className="side-nav"><Link className={active==='overview'?'active':''} to="/app"><LayoutDashboard size={17}/> Overview</Link><Link className={active==='bench'?'active':''} to="/app/bench"><Wrench size={17}/> My bench</Link></nav><div className="side-label">YOUR EVENT</div><div className="side-event"><span className="event-color"/><div><b>Repair operations</b><small>Live workspace</small></div><ChevronDown size={14}/></div><div className="side-help"><div className="help-icon"><CircleHelp size={17}/></div><b>Need a hand?</b><p>Start with the demo event to explore the workflow.</p><button onClick={()=>navigate('/app')}>Go to overview <ArrowRight size={13}/></button></div><div className="side-user"><div className="avatar-initials">{user?.name?.split(' ').map(n=>n[0]).slice(0,2).join('')}</div><div className="user-copy"><b>{user?.name}</b><small>{user?.email}</small></div><button className="icon-button" onClick={logout} aria-label="Sign out" title="Sign out"><LogOut size={16}/></button></div></aside>
    {navOpen && <button className="mobile-scrim" onClick={()=>setNavOpen(false)} aria-label="Close menu"/>}
    <div className="main-area"><header className="app-topbar"><button className="icon-button mobile-menu" onClick={()=>setNavOpen(!navOpen)} aria-label="Toggle navigation"><Menu/></button><div className="breadcrumbs"><span>WORKSPACE</span><ChevronRight size={13}/><b>{title}</b></div><div className="topbar-right"><span className="system-live"><i/> SYSTEM LIVE</span><button className="icon-button" aria-label="Notifications"><Bell size={17}/></button><div className="avatar-initials small-avatar">{user?.name?.split(' ').map(n=>n[0]).slice(0,2).join('')}</div></div></header><main className="workspace-content"><div className="page-title-row"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1></div><span className="date-stamp">BENCHLINE / REPAIR BAY</span></div>{children}</main></div>
  </div>;
}

function Dashboard() {
  const [events, setEvents] = useState<EventRow[]>([]); const [loading, setLoading] = useState(true); const [showCreate, setShowCreate] = useState(false); const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({name:'Saturday Repair Café',venue:'Riverside Community Workshop',description:'Bring an item, meet a fixer and keep good things in use.',capacity:100});
  const { toast } = useApp(); const navigate = useNavigate();
  const load = async () => { setLoading(true); try { setEvents(await api<EventRow[]>('/events/mine')); } catch(e) { toast({message:(e as Error).message,kind:'error'}); } finally { setLoading(false); } };
  useEffect(()=>{load();},[]);
  const create = async (e:FormEvent) => { e.preventDefault(); setBusy(true); try { const ev=await api<any>('/events',{method:'POST',body:JSON.stringify(form)}); await api(`/events/${ev.id}/open`,{method:'POST'}); toast({message:'Your repair event is open.',kind:'success'}); navigate(`/app/events/${ev.id}`); } catch(e){toast({message:(e as Error).message,kind:'error'});} finally{setBusy(false);} };
  const demo = async () => { setBusy(true); try { const d=await api<any>('/demo/seed',{method:'POST'}); toast({message:'Sample repair floor is ready.',kind:'success'}); navigate(`/e/${d.join_code}`); } catch(e){toast({message:(e as Error).message,kind:'error'});} finally{setBusy(false);} };
  return <AppShell title="Overview" eyebrow="YOUR WORKSHOP, AT A GLANCE" active="overview"><div className="welcome-row"><div><h2>Make room for the next fix.</h2><p>Pick up where your team left off, or open a new repair day.</p></div><div className="welcome-actions"><button className="button button-outline" onClick={demo} disabled={busy}><Sparkles size={15}/> Load demo</button><button className="button button-orange" onClick={()=>setShowCreate(true)}><Plus size={16}/> New event</button></div></div>
    {loading ? <div className="loading-panel"><div className="loader-line"/>Loading your events…</div> : events.length === 0 ? <div className="empty-state large-empty"><div className="empty-art"><Wrench size={34}/><span>+</span></div><h3>Your first repair day starts here.</h3><p>Create an event, invite your technicians and share the visitor link. You can also load sample data to explore BENCHLINE first.</p><div className="empty-actions"><button className="button button-orange" onClick={()=>setShowCreate(true)}><Plus size={15}/> Create event</button><button className="button button-outline" onClick={demo}><Sparkles size={15}/> Explore sample data</button></div></div> : <><div className="overview-stats"><MetricTile label="REPAIR EVENTS" value={events.length.toString()} icon={<ClipboardList/>} foot="Across your workspace"/><MetricTile label="OPEN EVENTS" value={events.filter(e=>e.status==='open').length.toString()} icon={<Radio/>} foot="Accepting visitor items"/><MetricTile label="EVENT CAPACITY" value={events.reduce((s,e)=>s+(e.capacity||0),0).toString()} icon={<Users/>} foot="Total ticket capacity"/></div><div className="section-bar"><div><span className="eyebrow">YOUR EVENT LIST</span><h3>Repair days</h3></div><button className="text-button" onClick={load}><RefreshCw size={14}/> Refresh</button></div><div className="event-list">{events.map(ev=><Link key={ev.id} to={`/app/events/${ev.id}`} className="event-list-row"><div className="event-date-block"><span>BENCH</span><b>{ev.name.slice(0,1).toUpperCase()}</b></div><div className="event-list-copy"><b>{ev.name}</b><small>{ev.venue} · {ev.tickets_count||0}/{ev.capacity||0} registrations</small></div><span className={`status ${ev.status==='open'?'status-green':'status-neutral'}`}>{ev.status==='open'?'Accepting repairs':ev.status}</span><ChevronRight size={18}/></Link>)}</div></>}
    {showCreate && <Modal title="Open a repair day" kicker="NEW EVENT" onClose={()=>setShowCreate(false)}><form className="form-stack" onSubmit={create}><label>Event name<input required minLength={3} maxLength={120} value={form.name} onChange={e=>setForm({...form,name:e.target.value})}/></label><label>Venue<input required minLength={2} maxLength={180} value={form.venue} onChange={e=>setForm({...form,venue:e.target.value})}/></label><label>Short description<textarea maxLength={600} value={form.description} onChange={e=>setForm({...form,description:e.target.value})}/></label><label>Maximum visitor items<input type="number" min={1} max={1000} value={form.capacity} onChange={e=>setForm({...form,capacity:Number(e.target.value)})}/></label><button className="button button-orange button-full" disabled={busy}>{busy?'Creating…':'Create and open event'} <ArrowRight size={15}/></button></form></Modal>}
  </AppShell>;
}

function MetricTile({label,value,icon,foot}:{label:string;value:string;icon:React.ReactNode;foot:string}){return <div className="metric-tile"><div className="metric-icon">{icon}</div><span>{label}</span><b>{value}</b><small>{foot}</small></div>}

function EventWorkspace() {
  const { eventId = '' } = useParams(); const [event,setEvent]=useState<any>(null); const [tickets,setTickets]=useState<Ticket[]>([]); const [loading,setLoading]=useState(true); const [filter,setFilter]=useState('all'); const [selected,setSelected]=useState<Ticket|null>(null); const [team,setTeam]=useState(false); const [inviteEmail,setInviteEmail]=useState(''); const [invitePath,setInvitePath]=useState(''); const [busy,setBusy]=useState(false);
  const {toast}=useApp();
  const load = async () => { try { const [e,t]=await Promise.all([api<any>(`/events/${eventId}`),api<Ticket[]>(`/events/${eventId}/tickets`)]);setEvent(e);setTickets(t); } catch(e){toast({message:(e as Error).message,kind:'error'});} finally{setLoading(false);} };
  useEffect(()=>{load();return subscribeLive(`/ws/events/${eventId}`,()=>load());},[eventId]);
  const transition = async (ticket:Ticket,status:string,note='') => { try { await api(`/tickets/${ticket.id}/transition`,{method:'POST',body:JSON.stringify({status,expected_version:ticket.version,note,visitor_message:!!note})});toast({message:`${ticket.ticket_number} moved to ${statusLabels[status]}.`,kind:'success'});setSelected(null);await load(); } catch(e){toast({message:(e as Error).message,kind:'error'});await load();} };
  const open = async () => { try { await api(`/events/${eventId}/open`,{method:'POST'});toast({message:'Event is now accepting registrations.',kind:'success'});load(); }catch(e){toast({message:(e as Error).message,kind:'error'});} };
  const invite = async (e:FormEvent) => {e.preventDefault();setBusy(true);try{const r=await api<any>(`/events/${eventId}/invites`,{method:'POST',body:JSON.stringify({email:inviteEmail})});setInvitePath(`${location.origin}/accept-invite?token=${r.invite_token}`);toast({message:'Technician invitation created.',kind:'success'});}catch(e){toast({message:(e as Error).message,kind:'error'});}finally{setBusy(false);}};
  const visible = tickets.filter(t=>filter==='all'||t.status===filter);
  if(loading) return <AppShell title="Repair floor" eyebrow="EVENT OPERATIONS" active="overview"><div className="loading-panel">Loading the repair floor…</div></AppShell>;
  if(!event) return <AppShell title="Repair floor" eyebrow="EVENT OPERATIONS" active="overview"><div className="empty-state"><h3>Event not available</h3><p>It may have been removed or you may not have access.</p></div></AppShell>;
  return <AppShell title={event.name} eyebrow="LIVE EVENT / REPAIR FLOOR" active="overview"><div className="event-hero-strip"><div><div className="event-kicker"><span className={`status ${event.status==='open'?'status-green':'status-neutral'}`}>{event.status}</span><span>·</span><span>{event.venue}</span></div><h2>Make every bench count.</h2><p>{event.description || 'Repairs in motion, all in one place.'}</p></div><div className="event-share"><small>VISITOR JOIN LINK</small><div><code>{`${location.origin}/e/${event.join_code}`}</code><button className="icon-button" title="Copy visitor link" onClick={()=>{navigator.clipboard.writeText(`${location.origin}/e/${event.join_code}`);toast({message:'Visitor link copied.',kind:'success'});}}><ClipboardList size={15}/></button></div><button className="text-button" onClick={()=>window.open(`/e/${event.join_code}`,'_blank')}>Preview visitor page <ExternalLink size={13}/></button></div></div>
    <div className="event-stats"><MetricTile label="REGISTERED" value={`${event.tickets_count}/${event.capacity}`} icon={<ClipboardList/>} foot="Visitor items"/><MetricTile label="WAITING" value={tickets.filter(t=>['submitted','triaged','queued'].includes(t.status)).length.toString()} icon={<Clock3/>} foot="Need a bench"/><MetricTile label="ON THE BENCH" value={tickets.filter(t=>['claimed','diagnosing','repairing','waiting_for_parts'].includes(t.status)).length.toString()} icon={<Wrench/>} foot="Active repairs"/><MetricTile label="READY / DONE" value={tickets.filter(t=>['ready_for_pickup','collected'].includes(t.status)).length.toString()} icon={<CheckCircle2/>} foot="Return to visitors"/></div>
    <div className="workspace-tabs"><span className="tab-active"><ClipboardList size={15}/> Live queue</span><button onClick={()=>setTeam(!team)}><Users size={15}/> Team & invites</button><Link to={`/app/events/${eventId}/report`}><Activity size={15}/> Event report <ArrowUpRight size={13}/></Link><button onClick={open} disabled={event.status==='open'}><Radio size={15}/> {event.status==='open'?'Event is open':'Open event'}</button></div>
    {team ? <div className="team-panel"><div><div className="eyebrow">ADD A REPAIRER</div><h3>Bring another pair of hands.</h3><p>Invite a technician by email. Copy the one-time invite link and share it with them.</p><form className="inline-form" onSubmit={invite}><input type="email" required value={inviteEmail} onChange={e=>setInviteEmail(e.target.value)} placeholder="technician@example.com"/><button className="button button-orange" disabled={busy}>Create invite <ArrowRight size={14}/></button></form>{invitePath&&<div className="invite-result"><b>Invitation link created</b><code>{invitePath}</code><button className="text-button" onClick={()=>navigator.clipboard.writeText(invitePath)}><ClipboardList size={13}/> Copy invite link</button></div>}</div><div className="team-note"><Users size={25}/><b>One invite. One event.</b><small>Technicians only receive access to the event they were invited to.</small></div></div> : <><div className="queue-heading"><div><div className="eyebrow">THE REPAIR LINE</div><h3>Visitor items <span>{tickets.length}</span></h3></div><div className="queue-tools"><select aria-label="Filter tickets" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">All statuses</option>{Object.entries(statusLabels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select><button className="icon-button" onClick={load} title="Refresh queue"><RefreshCw size={16}/></button></div></div>
    {visible.length===0?<div className="empty-state compact-empty"><div className="empty-art small-art"><ClipboardList/></div><h3>{tickets.length?'No items in this view.':'No repairs yet.'}</h3><p>{tickets.length?'Choose another status filter to see more tickets.':'Share the visitor link to start your first repair queue.'}</p></div>:<div className="queue-table-wrap"><table className="queue-table"><thead><tr><th>TICKET / ITEM</th><th>VISITOR</th><th>STATUS</th><th>ASSIGNED TO</th><th>PRIORITY</th><th/></tr></thead><tbody>{visible.map(t=><tr key={t.id} onClick={()=>setSelected(t)} tabIndex={0} onKeyDown={e=>e.key==='Enter'&&setSelected(t)}><td><b>{t.ticket_number}</b><span>{t.item_name}</span><small>{t.category}</small></td><td>{t.visitor_name}</td><td><span className={`status ${statusClass[t.status]}`}>{statusLabels[t.status]}</span></td><td>{t.assigned_technician||<span className="muted">Unassigned</span>}</td><td><span className={`priority priority-${t.priority}`}>{t.priority}</span></td><td><ChevronRight size={16}/></td></tr>)}</tbody></table></div>}</>}
    {selected&&<TicketModal ticket={selected} role="organiser" onClose={()=>setSelected(null)} onTransition={transition}/>}
  </AppShell>;
}

function TicketModal({ticket,role,onClose,onTransition}:{ticket:Ticket;role:string;onClose:()=>void;onTransition:(t:Ticket,s:string,n?:string)=>void}) {
  const [note,setNote]=useState(''); const [diagnosis,setDiagnosis]=useState(''); const [repairability,setRepairability]=useState('repairable'); const [busy,setBusy]=useState(false); const {toast}=useApp();
  const actions = role==='organiser' ? ({submitted:['triaged'],triaged:['queued']} as Record<string,string[]>)[ticket.status]||[] : ({claimed:['diagnosing'],diagnosing:['repairing','waiting_for_parts','not_repairable'],repairing:['waiting_for_parts','ready_for_pickup','not_repairable'],waiting_for_parts:['repairing','not_repairable']} as Record<string,string[]>)[ticket.status]||[];
  const saveDiagnosis=async()=>{setBusy(true);try{await api(`/tickets/${ticket.id}/diagnosis`,{method:'POST',body:JSON.stringify({findings:diagnosis,repairability})});toast({message:'Diagnosis saved.',kind:'success'});}catch(e){toast({message:(e as Error).message,kind:'error'});}finally{setBusy(false);}};
  return <div className="modal-backdrop" onMouseDown={e=>e.target===e.currentTarget&&onClose()}><div className="modal ticket-modal" role="dialog" aria-modal="true" aria-labelledby="ticket-title"><button className="icon-button modal-close" onClick={onClose} aria-label="Close"><X/></button><div className="modal-kicker">REPAIR TICKET / {ticket.ticket_number}</div><div className="ticket-title-row"><div><h2 id="ticket-title">{ticket.item_name}</h2><p>{ticket.category} · {ticket.visitor_name}</p></div><span className={`status ${statusClass[ticket.status]}`}>{statusLabels[ticket.status]}</span></div><div className="ticket-detail-block"><small>WHAT NEEDS FIXING</small><p>{ticket.issue}</p></div><div className="detail-pairs"><div><small>PRIORITY</small><b>{ticket.priority}</b></div><div><small>ASSIGNED TECHNICIAN</small><b>{ticket.assigned_technician||'Not assigned'}</b></div><div><small>VERSION</small><b>v{ticket.version}</b></div></div>
    {role==='technician'&&['claimed','diagnosing'].includes(ticket.status)&&<div className="diagnosis-form"><label>Diagnosis findings<textarea value={diagnosis} onChange={e=>setDiagnosis(e.target.value)} placeholder="Describe the fault and what you checked…"/></label><label>Assessment<select value={repairability} onChange={e=>setRepairability(e.target.value)}><option value="repairable">Repairable</option><option value="parts_required">Parts required</option><option value="not_repairable">Not repairable</option></select></label><button className="button button-outline" onClick={saveDiagnosis} disabled={busy||diagnosis.length<5}>Save diagnosis</button></div>}
    {actions.length>0&&<div className="transition-actions"><label>Visitor update (optional)<input value={note} onChange={e=>setNote(e.target.value)} placeholder="e.g. We found the loose connection." maxLength={500}/></label><div>{actions.map(action=><button key={action} className={`button ${action==='not_repairable'?'button-outline':'button-orange'}`} onClick={()=>onTransition(ticket,action,note)}>{statusLabels[action]} <ArrowRight size={14}/></button>)}</div></div>}
    {role==='organiser'&&ticket.status==='queued'&&<p className="modal-hint">Technicians can now claim this repair from My bench.</p>}
    </div></div>;
}

function TechnicianBench() {
  const [jobs,setJobs]=useState<{available:Ticket[];mine:Ticket[]}>({available:[],mine:[]}); const [loading,setLoading]=useState(true); const [selected,setSelected]=useState<Ticket|null>(null); const {toast,user}=useApp();
  const load=async()=>{try{setJobs(await api('/technician/jobs'));}catch(e){toast({message:(e as Error).message,kind:'error'});}finally{setLoading(false);}};
  useEffect(()=>{load();const cleanup=(user?.memberships||[]).map(m=>subscribeLive(`/ws/events/${m.event_id}`,()=>load()));return()=>cleanup.forEach(stop=>stop());},[user?.id]);
  const claim=async(t:Ticket)=>{try{await api(`/tickets/${t.id}/claim`,{method:'POST'});toast({message:`${t.ticket_number} is now on your bench.`,kind:'success'});await load();}catch(e){toast({message:(e as Error).message,kind:'error'});await load();}};
  const transition=async(t:Ticket,status:string,note='')=>{try{await api(`/tickets/${t.id}/transition`,{method:'POST',body:JSON.stringify({status,expected_version:t.version,note,visitor_message:!!note})});toast({message:`Repair updated: ${statusLabels[status]}.`,kind:'success'});setSelected(null);await load();}catch(e){toast({message:(e as Error).message,kind:'error'});await load();}};
  return <AppShell title="My bench" eyebrow="TECHNICIAN WORKSPACE" active="bench"><div className="welcome-row"><div><h2>One repair. Your full attention.</h2><p>Claim a queued item, record your diagnosis and keep its visitor informed.</p></div><button className="button button-outline" onClick={load}><RefreshCw size={14}/> Refresh</button></div>
    <div className="bench-columns"><section><div className="section-bar"><div><span className="eyebrow">AVAILABLE WORK</span><h3>Ready to claim <span>{jobs.available.length}</span></h3></div></div>{loading?<div className="loading-panel">Loading available repairs…</div>:jobs.available.length===0?<div className="empty-state compact-empty"><div className="empty-art small-art"><Wrench/></div><h3>The queue is clear.</h3><p>New items will appear here when the organiser triages and queues them.</p></div>:<div className="bench-job-list">{jobs.available.map(t=><div className="bench-job" key={t.id}><div className="job-left"><span className="job-chip">{t.ticket_number}</span><h4>{t.item_name}</h4><p>{t.category} · {t.visitor_name}</p><small>{t.issue}</small></div><div className="job-right"><span className={`priority priority-${t.priority}`}>{t.priority}</span><button className="button button-orange button-small" onClick={()=>claim(t)}>Claim repair <ArrowRight size={14}/></button></div></div>)}</div>}</section>
      <section><div className="section-bar"><div><span className="eyebrow">YOUR ACTIVE ASSIGNMENT</span><h3>On my bench <span>{jobs.mine.length}/1</span></h3></div></div>{jobs.mine.length===0?<div className="empty-state compact-empty"><div className="empty-art small-art"><HardHat/></div><h3>Your bench is open.</h3><p>Claim one repair at a time. The queue will update for everyone.</p></div>:jobs.mine.map(t=><div className="active-job" key={t.id}><div className="active-job-top"><span>{t.ticket_number}</span><span className={`status ${statusClass[t.status]}`}>{statusLabels[t.status]}</span></div><h3>{t.item_name}</h3><p>{t.issue}</p><div className="active-job-visitor"><small>VISITOR</small><b>{t.visitor_name}</b></div><button className="button button-dark button-full" onClick={()=>setSelected(t)}>Update repair <ArrowRight size={14}/></button></div>)}</section></div>
    {selected&&<TicketModal ticket={selected} role="technician" onClose={()=>setSelected(null)} onTransition={transition}/>}
  </AppShell>;
}

function PublicEvent() {
  const {joinCode=''}=useParams(); const [event,setEvent]=useState<any>(null); const [loading,setLoading]=useState(true); const [busy,setBusy]=useState(false); const [error,setError]=useState(''); const [ticket,setTicket]=useState<any>(null);
  const [form,setForm]=useState({visitor_name:'',item_name:'',category:'Electronics',issue:'',priority:'normal'}); const navigate=useNavigate();
  useEffect(()=>{api(`/public/events/${joinCode}`).then(setEvent).catch(e=>setError((e as Error).message)).finally(()=>setLoading(false));},[joinCode]);
  const submit=async(e:FormEvent)=>{e.preventDefault();setError('');setBusy(true);try{const r=await api<any>(`/public/events/${joinCode}/tickets`,{method:'POST',body:JSON.stringify(form)});setTicket(r);navigate(`/track/${r.ticket_number}?token=${encodeURIComponent(r.tracking_token)}`,{replace:true});}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
  return <div className="visitor-page"><PublicHeader/><main className="visitor-main wrap"><div className="visitor-intro"><div className="eyebrow"><span className="eyebrow-dot"/> VISITOR CHECK-IN</div><h1>BRING IT IN.<br/><span>WE'LL TAKE IT FROM HERE.</span></h1><p>Tell the repair team what brought you here. We'll give you a private ticket to follow every step.</p></div>{loading?<div className="loading-panel">Checking event details…</div>:error?<div className="empty-state"><h3>This event isn't available.</h3><p>{error}</p><Link to="/" className="button button-dark">Back to BENCHLINE</Link></div>:event&&<div className="visitor-form-layout"><div className="event-info-card"><div className="event-info-icon"><Wrench size={24}/></div><div className="eyebrow">YOU'RE CHECKING INTO</div><h2>{event.name}</h2><p>{event.description}</p><div className="event-info-line"><span><Activity size={15}/> {event.venue}</span><span><ClipboardList size={15}/> {event.spots_remaining} spots left</span></div><div className="visitor-reassure"><ShieldCheck size={17}/><span><b>No account required.</b><small>Your private tracking link is shown after registration.</small></span></div></div><form className="visitor-form card" onSubmit={submit}><div className="form-heading"><span className="eyebrow">REPAIR INTAKE / 01</span><h2>What needs a second life?</h2><p>Give the team enough detail to find the right bench.</p></div><label>Your name<input required minLength={2} maxLength={100} value={form.visitor_name} onChange={e=>setForm({...form,visitor_name:e.target.value})} placeholder="Your name"/></label><label>What are you bringing?<input required minLength={2} maxLength={120} value={form.item_name} onChange={e=>setForm({...form,item_name:e.target.value})} placeholder="e.g. Desk lamp"/></label><div className="two-fields"><label>Category<select value={form.category} onChange={e=>setForm({...form,category:e.target.value})}>{event.categories.map((c:string)=><option key={c}>{c}</option>)}</select></label><label>Priority<select value={form.priority} onChange={e=>setForm({...form,priority:e.target.value})}><option value="normal">Normal</option><option value="low">Low</option><option value="high">High</option></select></label></div><label>What's going wrong?<textarea required minLength={8} maxLength={1000} rows={4} value={form.issue} onChange={e=>setForm({...form,issue:e.target.value})} placeholder="Tell us what happens when you try to use it…"/></label>{error&&<div className="form-error">{error}</div>}<button className="button button-orange button-full" disabled={busy||event.spots_remaining<=0}>{busy?'Registering item…':'Get my repair ticket'} <ArrowRight size={15}/></button><small className="form-privacy"><ShieldCheck size={13}/> Your ticket link is private. Don't share it publicly.</small></form></div>}</main><footer className="public-footer wrap"><span>BENCHLINE / VISITOR CHECK-IN</span><span>EVERY REPAIR HAS A PLACE.</span></footer></div>;
}

function VisitorTracking() {
  const {ticketNumber=''}=useParams();const [search]=useSearchParams();const token=search.get('token')||'';const [data,setData]=useState<any>(null);const [loading,setLoading]=useState(true);const [error,setError]=useState('');const [busy,setBusy]=useState(false);const {toast}=useApp();
  const load=async()=>{try{setData(await api(`/public/tickets/${ticketNumber}?token=${encodeURIComponent(token)}`));setError('');}catch(e){setError((e as Error).message);}finally{setLoading(false);}};
  useEffect(()=>{if(!token){setError('Your private tracking link is incomplete.');setLoading(false);return;}load();return subscribeLive(`/ws/tickets/${ticketNumber}?token=${encodeURIComponent(token)}`,()=>load());},[ticketNumber,token]);
  const collect=async()=>{setBusy(true);try{const r=await api(`/public/tickets/${ticketNumber}/collect?token=${encodeURIComponent(token)}`,{method:'POST'});setData(r);toast({message:'Collection confirmed. Thank you!',kind:'success'});}catch(e){toast({message:(e as Error).message,kind:'error'});}finally{setBusy(false);}};
  const timeline=(data?.timeline||[]).filter((x:any)=>x.status!=='submitted'||true);
  return <div className="tracking-page"><PublicHeader/><main className="tracking-main wrap">{loading?<div className="loading-panel">Finding your repair ticket…</div>:error?<div className="empty-state"><div className="empty-art"><ClipboardList/></div><h3>We couldn't open this ticket.</h3><p>{error}</p><Link to="/" className="button button-dark">Back to BENCHLINE</Link></div>:data&&<><div className="tracking-top"><div className="eyebrow"><span className="eyebrow-dot"/> PRIVATE REPAIR TRACKER</div><div className="ticket-code">{data.ticket_number}</div><h1>{data.item_name}<span> is in good hands.</span></h1><p>{data.event_name} · {data.venue}</p></div><div className="tracking-grid"><section className="tracking-status-card"><div className="tracking-status-head"><div><small>CURRENT STATUS</small><h2>{statusLabels[data.status]||data.status}</h2></div><span className={`status ${statusClass[data.status]}`}>{data.status==='ready_for_pickup'?'Ready to collect':statusLabels[data.status]}</span></div><div className="progress-track"><i style={{width:`${['submitted','triaged','queued','claimed','diagnosing','repairing','waiting_for_parts','ready_for_pickup','collected'].indexOf(data.status)>=0?Math.max(8,(['submitted','triaged','queued','claimed','diagnosing','repairing','waiting_for_parts','ready_for_pickup','collected'].indexOf(data.status)+1)/9*100):40}%`}}/></div><div className="tracking-tech"><div className="tech-symbol"><Wrench size={19}/></div><div><small>YOUR REPAIRER</small><b>{data.assigned_technician||'Finding the right bench'}</b></div><span className="live-pill"><i/> LIVE</span></div>{data.status==='ready_for_pickup'&&<div className="pickup-box"><div><b>Your item is ready.</b><p>Head to the event desk and confirm collection after you receive it.</p></div><button className="button button-orange" onClick={collect} disabled={busy}>{busy?'Confirming…':'Confirm collection'} <Check size={15}/></button></div>}{data.status==='collected'&&<div className="collected-box"><CheckCircle2/><span><b>Back in your hands.</b><small>Thanks for helping keep a good thing in use.</small></span></div>}</section><section className="timeline-card"><div className="eyebrow">REPAIR TIMELINE</div><h3>Every step, as it happens.</h3><div className="timeline">{timeline.length===0?<p className="muted">Your repair timeline will appear here.</p>:timeline.map((a:any,i:number)=><div className="timeline-item" key={i}><span className={`timeline-dot ${i===timeline.length-1?'latest':''}`}/><div><b>{statusLabels[a.status]||a.status}</b>{a.note&&<p>{a.note}</p>}<small>{new Date(a.at).toLocaleString()}</small></div></div>)}</div></section></div><div className="tracking-footnote"><ShieldCheck size={15}/> This page is private to your ticket. Keep the link somewhere safe.</div></>}</main></div>;
}

function AcceptInvite(){const [search]=useSearchParams();const token=search.get('token')||'';const [name,setName]=useState('');const [password,setPassword]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState('');const {setUser,toast,refreshUser}=useApp();const nav=useNavigate();const submit=async(e:FormEvent)=>{e.preventDefault();setBusy(true);setError('');try{const u=await api<User>('/auth/accept-invite',{method:'POST',body:JSON.stringify({token,name,password})});setUser(u);await refreshUser();toast({message:'Welcome to the repair team.',kind:'success'});nav('/app/bench');}catch(e){setError((e as Error).message);}finally{setBusy(false);}};return <div className="auth-screen"><Link to="/" className="brand-lockup"><Mark/><span>BENCHLINE</span></Link><div className="auth-card"><div className="eyebrow">TECHNICIAN INVITATION</div><h1>JOIN THE BENCH.</h1><p>Set up your technician account to accept and track repair assignments.</p><form className="form-stack" onSubmit={submit}><label>Your name<input required minLength={2} maxLength={100} value={name} onChange={e=>setName(e.target.value)} autoComplete="name"/></label><label>Create a password<input required type="password" minLength={12} maxLength={128} value={password} onChange={e=>setPassword(e.target.value)} autoComplete="new-password"/></label>{error&&<div className="form-error">{error}</div>}<button className="button button-orange button-full" disabled={busy||!token}>{busy?'Joining…':'Accept invitation'} <ArrowRight size={15}/></button></form></div></div>;}

function EventReport(){const {eventId=''}=useParams();const [report,setReport]=useState<any>(null);const [error,setError]=useState('');const [loading,setLoading]=useState(true);const {toast}=useApp();useEffect(()=>{api(`/events/${eventId}/summary`).then(setReport).catch(e=>setError((e as Error).message)).finally(()=>setLoading(false));},[eventId]);const download=async()=>{try{const r=await fetch(`/api/events/${eventId}/report.csv`,{credentials:'include'});if(!r.ok)throw new Error('Could not download report');const blob=await r.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=`benchline-${eventId.slice(0,8)}.csv`;a.click();URL.revokeObjectURL(url);}catch(e){toast({message:(e as Error).message,kind:'error'});}};return <AppShell title="Event report" eyebrow="CLOSE THE LOOP" active="overview"><div className="report-top"><div><h2>{report?.event?.name||'Repair impact'}</h2><p>A saved snapshot of repair outcomes, workload and parts use.</p></div><button className="button button-orange" onClick={download} disabled={!report}><Download size={15}/> Export CSV</button></div>{loading?<div className="loading-panel">Calculating event impact…</div>:error?<div className="form-error">{error}</div>:report&&<><div className="report-metrics"><MetricTile label="ITEMS REGISTERED" value={String(report.total_registered)} icon={<ClipboardList/>} foot="Total visitors checked in"/><MetricTile label="REPAIRED / READY" value={String(report.repaired_or_ready)} icon={<CheckCircle2/>} foot={`${report.repair_completion_rate}% of registered items`}/><MetricTile label="NOT REPAIRABLE" value={String(report.not_repairable)} icon={<CircleHelp/>} foot="Could not be fixed"/><MetricTile label="PARTS USED" value={String(report.parts_used)} icon={<Package/>} foot="Components recorded"/></div><div className="report-columns"><section className="report-panel"><div className="eyebrow">OUTCOME BREAKDOWN</div><h3>Where every item landed.</h3>{Object.entries(report.by_status).map(([k,v])=><div className="report-bar-row" key={k}><div><span>{statusLabels[k]||k}</span><b>{String(v)}</b></div><i><span style={{width:`${report.total_registered?Number(v)/report.total_registered*100:0}%`}}/></i></div>)}</section><section className="report-panel"><div className="eyebrow">ITEM CATEGORIES</div><h3>What came through the door.</h3>{Object.entries(report.by_category).length===0?<p className="muted">No categories recorded yet.</p>:Object.entries(report.by_category).map(([k,v])=><div className="category-row" key={k}><span>{k}</span><b>{String(v)}</b></div>)}</section></div></>}</AppShell>;}

function Modal({title,kicker,children,onClose}:{title:string;kicker:string;children:React.ReactNode;onClose:()=>void}){return <div className="modal-backdrop" onMouseDown={e=>e.target===e.currentTarget&&onClose()}><div className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title"><button className="icon-button modal-close" aria-label="Close" onClick={onClose}><X/></button><div className="modal-kicker">{kicker}</div><h2 id="modal-title">{title}</h2>{children}</div></div>;}
function NotFound(){return <div className="auth-screen"><Mark/><h1>THAT PAGE ISN'T ON THIS BENCH.</h1><p>The link may have moved or expired.</p><Link className="button button-orange" to="/">Back to BENCHLINE <ArrowRight size={14}/></Link></div>;}

export default App;
