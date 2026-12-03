import {
    Search,
    Bell
  } from "lucide-react";

  import { useEffect, useState } from "react";
  import { useNavigate } from "react-router-dom";
  import { get } from "../lib/api";
  import AgentSwitch from "./AgentSwitch";
  
  
  function Topbar() {
    const fullName =
      localStorage.getItem("full_name") ||
      "MediLink User";
  
    const role =
      localStorage.getItem("role");

    const navigate = useNavigate();
    const [open, setOpen] = useState(0);

    useEffect(() => {
      if (role !== "doctor") return undefined;
      const load = () => get("/alerts/count").then((a) => setOpen(a.open)).catch(() => {});
      load();
      const timer = setInterval(load, 4000);
      return () => clearInterval(timer);
    }, [role]);
  
  
    const initials = fullName
      .split(" ")
      .map((part) => part[0])
      .join("")
      .slice(0, 2)
      .toUpperCase();
  
  
    return (
      <header className="topbar-new">
  
        <div className="breadcrumbs">
          <span>MediLink</span>
          <span className="breadcrumb-divider">/</span>
          <strong>
            {role === "doctor"
              ? "Clinical Workspace"
              : "Administrative Workspace"}
          </strong>
        </div>
  
  
        <div className="topbar-actions">
  
          <button className="icon-button">
            <Search size={18} />
          </button>
  
          <button
            className="icon-button bell"
            title={open > 0 ? `${open} open ward alerts` : "No open ward alerts"}
            onClick={() => role === "doctor" && navigate("/ward")}
          >
            <Bell size={18} />
            {open > 0 && <b>{open}</b>}
          </button>
  
          <AgentSwitch />
  
  
          <div className="topbar-divider"></div>
  
  
          <div className="user-avatar">
            {initials}
          </div>
  
  
          <div className="topbar-user">
            <strong>{fullName}</strong>
  
            <span>
              {role === "doctor"
                ? "Clinical User"
                : "Administrative User"}
            </span>
          </div>
  
  
          <span className="top-role">
            {role === "doctor"
              ? "Clinical Access"
              : "Admin Access"}
          </span>
  
        </div>
  
      </header>
    );
  }
  
  export default Topbar;