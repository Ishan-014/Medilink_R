import {
  BrowserRouter,
  Routes,
  Route,
  Navigate
} from "react-router-dom";

import Login from "./pages/Login";
import DoctorDashboard from "./pages/DoctorDashboard";
import ReceptionistDashboard from "./pages/ReceptionistDashboard";
import DoctorPatient from "./pages/DoctorPatient";
import ReceptionistPatient from "./pages/ReceptionistPatient";
import AIWorkspace from "./pages/AIWorkspace";
import CareTeam from "./pages/CareTeam";
import Approvals from "./pages/Approvals";
import McpExplorer from "./pages/McpExplorer";
import Ward from "./pages/Ward";
import Scribe from "./pages/Scribe";
import Handover from "./pages/Handover";
import Results from "./pages/Results";
import Billing from "./pages/Billing";
import AttackLab from "./pages/AttackLab";
import PhoneLine from "./pages/PhoneLine";


function App() {
  return (
    <BrowserRouter>

      <Routes>

        <Route
          path="/"
          element={<Login />}
        />


        <Route
          path="/doctor"
          element={<DoctorDashboard />}
        />


        <Route
          path="/doctor/patient/:patientId"
          element={<DoctorPatient />}
        />


        <Route
          path="/receptionist"
          element={<ReceptionistDashboard />}
        />


        <Route
          path="/receptionist/patient/:patientId"
          element={<ReceptionistPatient />}
        />


        <Route
          path="/ai"
          element={<AIWorkspace />}
        />


        <Route path="/care-team" element={<CareTeam />} />
        <Route path="/approvals" element={<Approvals />} />
        <Route path="/mcp" element={<McpExplorer />} />
        <Route path="/ward" element={<Ward />} />
        <Route path="/scribe" element={<Scribe />} />
        <Route path="/handover" element={<Handover />} />
        <Route path="/results" element={<Results />} />
        <Route path="/attack-lab" element={<AttackLab />} />
        <Route path="/billing" element={<Billing />} />
        <Route path="/phone-line" element={<PhoneLine />} />


        <Route
          path="*"
          element={
            <Navigate
              to="/"
              replace
            />
          }
        />

      </Routes>

    </BrowserRouter>
  );
}

export default App;