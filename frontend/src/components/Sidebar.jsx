import {
    LayoutDashboard,
    Users,
    BrainCircuit,
    CalendarDays,
    ClipboardCheck,
    Network,
    HeartPulse,
    FileText,
    ArrowRightLeft,
    FlaskConical,
    ReceiptText,
    Swords,
    Plug,
    PhoneCall,
    LogOut,
    Sparkles
  } from "lucide-react";
  
  import { useEffect, useState } from "react";
  import { get } from "../lib/api";

  import {
    useLocation,
    useNavigate
  } from "react-router-dom";
  
  
  function Sidebar() {
    const navigate = useNavigate();
    const location = useLocation();
  
    const role = localStorage.getItem("role");

    const [waiting, setWaiting] = useState(0);

    useEffect(() => {
      if (!localStorage.getItem("access_token")) return undefined;
      const load = () => get("/overview").then((o) => setWaiting(o.waiting)).catch(() => {});
      load();
      const timer = setInterval(load, 5000);
      return () => clearInterval(timer);
    }, [location.pathname]);
  
    const base =
      role === "doctor"
        ? "/doctor"
        : "/receptionist";
  
  
    const logout = () => {
      localStorage.clear();
      navigate("/");
    };
  
  
    const dashboardActive =
      location.pathname === base &&
      !location.hash;
  
    const patientsActive =
      location.pathname.includes("/patient/") ||
      location.hash === "#patients";
  
    const aiActive =
      location.pathname === "/ai";
  
    const appointmentsActive =
      location.hash === "#appointments";
  
  
    return (
      <aside className="sidebar">
  
        <div className="brand" onClick={() => navigate(base)}>
          <div className="brand-icon">
            <Sparkles size={19} strokeWidth={2.2} />
          </div>
  
          <div>
            <div className="brand-name">MediLink</div>
            <div className="brand-subtitle">HEALTHCARE</div>
          </div>
        </div>
  
  
        <nav className="sidebar-nav">
  
          <button
            className={`sidebar-link ${dashboardActive ? "active" : ""}`}
            onClick={() => navigate(base)}
          >
            <LayoutDashboard size={18} />
            <span>Dashboard</span>
          </button>
  
  
          <button
            className={`sidebar-link ${patientsActive ? "active" : ""}`}
            onClick={() => navigate(`${base}#patients`)}
          >
            <Users size={18} />
            <span>Patients</span>
          </button>
  
  
          <button
            className={`sidebar-link ${aiActive ? "active" : ""}`}
            onClick={() => navigate("/ai")}
          >
            <BrainCircuit size={18} />
            <span>MediLink AI</span>
          </button>

          {role === "doctor" && (
            <button
              className={`sidebar-link ${location.pathname === "/ward" ? "active" : ""}`}
              onClick={() => navigate("/ward")}
            >
              <HeartPulse size={18} />
              <span>Ward</span>
            </button>
          )}

          {role === "doctor" && (
            <button
              className={`sidebar-link ${location.pathname === "/care-team" ? "active" : ""}`}
              onClick={() => navigate("/care-team")}
            >
              <Network size={18} />
              <span>Care Team</span>
            </button>
          )}

          <button
            className={`sidebar-link ${location.pathname === "/approvals" ? "active" : ""}`}
            onClick={() => navigate("/approvals")}
          >
            <ClipboardCheck size={18} />
            <span>Approvals</span>
            {waiting > 0 && <b className="nav-count">{waiting}</b>}
          </button>

          {role === "doctor" && (
            <button
              className={`sidebar-link ${location.pathname === "/scribe" ? "active" : ""}`}
              onClick={() => navigate("/scribe")}
            >
              <FileText size={18} />
              <span>Scribe</span>
            </button>
          )}

          {role === "doctor" && (
            <button
              className={`sidebar-link ${location.pathname === "/handover" ? "active" : ""}`}
              onClick={() => navigate("/handover")}
            >
              <ArrowRightLeft size={18} />
              <span>Handover</span>
            </button>
          )}

          {role === "doctor" && (
            <button
              className={`sidebar-link ${location.pathname === "/results" ? "active" : ""}`}
              onClick={() => navigate("/results")}
            >
              <FlaskConical size={18} />
              <span>Results</span>
            </button>
          )}

          {role === "receptionist" && (
            <button
              className={`sidebar-link ${location.pathname === "/billing" ? "active" : ""}`}
              onClick={() => navigate("/billing")}
            >
              <ReceiptText size={18} />
              <span>Billing</span>
            </button>
          )}

          {role === "doctor" && (
            <button
              className={`sidebar-link ${location.pathname === "/attack-lab" ? "active" : ""}`}
              onClick={() => navigate("/attack-lab")}
            >
              <Swords size={18} />
              <span>Attack Lab</span>
            </button>
          )}

          {role === "doctor" && (
            <button
              className={`sidebar-link ${location.pathname === "/mcp" ? "active" : ""}`}
              onClick={() => navigate("/mcp")}
            >
              <Plug size={18} />
              <span>MCP Explorer</span>
            </button>
          )}
  
  
          <button
            className={`sidebar-link ${location.pathname === "/phone-line" ? "active" : ""}`}
            onClick={() => navigate("/phone-line")}
          >
            <PhoneCall size={18} />
            <span>Phone line</span>
          </button>

          <button
            className={`sidebar-link ${appointmentsActive ? "active" : ""}`}
            onClick={() => navigate(`${base}#appointments`)}
          >
            <CalendarDays size={18} />
            <span>Appointments</span>
          </button>
  
        </nav>
  
  
        <div className="sidebar-bottom">
  
          <div className="portal-card">
  
            <div className="portal-status">
              <span className="online-dot"></span>
  
              <div>
                <span className="tiny-label">ACTIVE PORTAL</span>
  
                <strong>
                  {role === "doctor"
                    ? "Physician Duty"
                    : "Reception Desk"}
                </strong>
              </div>
            </div>
  
            <span className="role-pill">
              {role === "doctor"
                ? "Doctor"
                : "Receptionist"}
            </span>
  
          </div>
  
  
          <button
            className="signout-button"
            onClick={logout}
          >
            <LogOut size={17} />
            Sign Out
          </button>
  
        </div>
  
      </aside>
    );
  }
  
  export default Sidebar;