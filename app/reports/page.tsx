import EvidencePanel from "@/components/evidence-panel";
import ReportHistory from "@/components/report-history";
export default function ReportsPage() {
  return (
    <section className="module-page reports-page">
      <header className="page-heading">
        <p>RESULTS & PROVENANCE</p>
        <h1>Reports & Evidence</h1>
        <span>
          Review your latest result, reopen saved runs, and check sources and execution trace.
        </span>
      </header>
      <section className="module-card result-panel">
        <EvidencePanel report />
      </section>
      <ReportHistory />
    </section>
  );
}
