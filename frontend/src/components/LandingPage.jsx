import {
  ArrowDown, ArrowRight, Bot, Boxes, Braces, Database, FileSpreadsheet,
  GitBranch, Layers3, Network, Search, ShieldCheck, Sparkles,
} from "lucide-react";
import "./LandingPage.css";

const capabilities = [
  {
    icon: <FileSpreadsheet size={19} />,
    title: "Bring spreadsheets together",
    description: "Upload CSV or Excel workbooks and select the sheets you want to explore.",
  },
  {
    icon: <Search size={19} />,
    title: "Ask in everyday language",
    description: "Retrieve relevant spreadsheet evidence and use it to ground AI-assisted answers.",
  },
  {
    icon: <Braces size={19} />,
    title: "Inspect SQL analysis",
    description: "Generate SQL for analysis, review the highlighted query, and inspect its results.",
  },
  {
    icon: <Network size={19} />,
    title: "Explore data relationships",
    description: "View the knowledge graph and follow connected spreadsheet information.",
  },
];

const workflow = [
  { number: "01", label: "Upload", detail: "CSV and Excel sheets" },
  { number: "02", label: "Prepare", detail: "Structured rows and searchable context" },
  { number: "03", label: "Explore", detail: "Questions, SQL, and graph relationships" },
  { number: "04", label: "Review", detail: "Answers with supporting evidence" },
];

export default function LandingPage({ onEnter }) {
  return (
    <main className="project-home">
      <a className="project-skip-link" href="#project-main">Skip to content</a>
      <header className="project-nav">
        <a className="project-brand" href="#top" aria-label="GraphSheet AI home">
          <span className="project-brand-mark">G</span>
          <span>GraphSheet <strong>AI</strong></span>
        </a>
        <nav className="project-nav-links" aria-label="Project navigation">
          <a href="#capabilities">Capabilities</a>
          <a href="#workflow">How it works</a>
          <a href="#architecture">Architecture</a>
        </nav>
        <button type="button" className="project-nav-cta" onClick={onEnter}>
          Open workspace <ArrowRight size={16} aria-hidden="true" />
        </button>
      </header>

      <section className="project-hero" id="top" aria-labelledby="project-title">
        <div className="project-hero-copy" id="project-main">
          <p className="project-eyebrow"><Sparkles size={14} /> AI-ASSISTED SPREADSHEET ANALYSIS</p>
          <h1 id="project-title">Turn spreadsheet questions into <span>clear answers.</span></h1>
          <p className="project-hero-summary">
            GraphSheet AI brings spreadsheet exploration, evidence retrieval,
            SQL analysis, and knowledge-graph relationships into one workspace.
          </p>
          <div className="project-hero-actions">
            <button type="button" className="project-primary-cta" onClick={onEnter}>
              Explore the workspace <ArrowRight size={17} aria-hidden="true" />
            </button>
            <a className="project-text-link" href="#workflow">
              See how it works <ArrowDown size={15} aria-hidden="true" />
            </a>
          </div>
          <div className="project-trust-row" aria-label="Project capabilities">
            <span><ShieldCheck size={15} /> Evidence-aware answers</span>
            <span><Database size={15} /> Spreadsheet-first workflow</span>
          </div>
        </div>

        <div className="project-hero-visual" aria-label="Illustration of the GraphSheet analysis workflow">
          <div className="project-orbit orbit-one" />
          <div className="project-orbit orbit-two" />
          <div className="project-glass-card">
            <div className="project-card-topline">
              <span className="project-live-indicator" />
              <span>YOUR DATA WORKFLOW</span>
              <span className="project-card-menu" aria-hidden="true">•••</span>
            </div>
            <div className="project-flow-step">
              <span className="project-flow-icon"><FileSpreadsheet size={17} /></span>
              <span><strong>Spreadsheet</strong><small>CSV · Excel workbook</small></span>
              <span className="project-flow-check">✓</span>
            </div>
            <div className="project-flow-connector"><i /></div>
            <div className="project-flow-step">
              <span className="project-flow-icon lavender"><Layers3 size={17} /></span>
              <span><strong>Searchable context</strong><small>Relevant rows and evidence</small></span>
              <span className="project-flow-check">✓</span>
            </div>
            <div className="project-flow-connector"><i /></div>
            <div className="project-question-card">
              <span className="project-question-icon"><Bot size={16} /></span>
              <span><small>ASK YOUR DATA</small><strong>What should I investigate?</strong></span>
              <ArrowRight size={16} />
            </div>
            <div className="project-output-row">
              <span><Braces size={15} /> SQL analysis</span>
              <span><GitBranch size={15} /> Graph context</span>
              <span><Search size={15} /> Evidence</span>
            </div>
          </div>
          <div className="project-floating-node node-a" aria-hidden="true"><Network size={19} /></div>
          <div className="project-floating-node node-b" aria-hidden="true"><Boxes size={18} /></div>
        </div>
      </section>

      <section className="project-capabilities" id="capabilities" aria-labelledby="capabilities-title">
        <div className="project-section-heading">
          <p className="project-eyebrow">ONE WORKSPACE, FOUR WAYS TO EXPLORE</p>
          <h2 id="capabilities-title">From a workbook to a better question.</h2>
          <p>Use the features that are already connected to the project’s data services.</p>
        </div>
        <div className="project-capability-grid">
          {capabilities.map((capability, index) => (
            <article className="project-capability-card" key={capability.title}>
              <div className={`project-capability-icon tint-${index + 1}`}>{capability.icon}</div>
              <h3>{capability.title}</h3>
              <p>{capability.description}</p>
              <span className="project-card-index">0{index + 1}</span>
            </article>
          ))}
        </div>
      </section>

      <section className="project-workflow" id="workflow" aria-labelledby="workflow-title">
        <div className="project-workflow-heading">
          <p className="project-eyebrow">A SIMPLE PATH THROUGH THE DATA</p>
          <h2 id="workflow-title">How GraphSheet AI works</h2>
        </div>
        <ol className="project-workflow-list">
          {workflow.map((step) => (
            <li key={step.number}>
              <span className="project-step-number">{step.number}</span>
              <span className="project-step-copy"><strong>{step.label}</strong><small>{step.detail}</small></span>
              {step.number !== "04" && <ArrowRight className="project-step-arrow" size={17} aria-hidden="true" />}
            </li>
          ))}
        </ol>
      </section>

      <section className="project-architecture" id="architecture" aria-labelledby="architecture-title">
        <div className="project-architecture-copy">
          <p className="project-eyebrow">BUILT FOR EXPLAINABLE DATA EXPLORATION</p>
          <h2 id="architecture-title">A practical bridge between spreadsheets and AI.</h2>
          <p>
            A React interface connects to a FastAPI service. The backend prepares
            spreadsheet data for structured analysis and retrieval, then combines
            relevant context with the selected analysis flow.
          </p>
          <button type="button" className="project-text-link" onClick={onEnter}>
            View the working project <ArrowRight size={15} aria-hidden="true" />
          </button>
        </div>
        <div className="project-stack" aria-label="Project technology layers">
          <div><span className="stack-icon"><Layers3 size={17} /></span><span><strong>Experience</strong><small>React · interactive workspace</small></span></div>
          <div><span className="stack-icon"><Braces size={17} /></span><span><strong>Application API</strong><small>FastAPI · upload, chat, and analysis</small></span></div>
          <div><span className="stack-icon"><Database size={17} /></span><span><strong>Data and retrieval</strong><small>SQLite · SQL · vector search · graph</small></span></div>
          <div><span className="stack-icon"><Bot size={17} /></span><span><strong>AI services</strong><small>Embeddings and language-model responses</small></span></div>
        </div>
      </section>

      <footer className="project-home-footer">
        <a className="project-brand" href="#top">
          <span className="project-brand-mark">G</span>
          <span>GraphSheet <strong>AI</strong></span>
        </a>
        <span>AI-powered spreadsheet analysis</span>
        <button type="button" onClick={onEnter}>Open workspace <ArrowRight size={15} /></button>
      </footer>
    </main>
  );
}
