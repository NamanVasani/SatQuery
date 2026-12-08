import ReportHistory from "@/components/report-history";
export default function ReportsPage() {
  return (
    <section className="module-page reports-page">
      <header className="page-heading">
        <p>YOUR RESULTS</p>
        <h1>Reports</h1>
        <span>Every analysis you ran, with its answer, images and graphs. Open one, download it as a PDF, or delete it.</span>
      </header>
      <ReportHistory />
    </section>
  );
}
