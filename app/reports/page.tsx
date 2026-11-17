import EvidencePanel from "@/components/evidence-panel";
export default function ReportsPage() {
  return (
    <section className="module-page reports-page">
      <header className="page-heading">
        <p>RESULTS & PROVENANCE</p>
        <h1>Reports & Evidence</h1>
        <span>
          Review your latest result and its original query settings, sources and execution trace.
        </span>
      </header>
      <section className="module-card result-panel">
        <EvidencePanel report />
      </section>
      <p className="module-note">
        Results remain available while you navigate this workspace. Download the JSON report before
        refreshing or closing the page.
      </p>
    </section>
  );
}
