import { ArrowRight } from "lucide-react";
import { DEPARTMENTS } from "../departments";

/** Empty-state welcome screen with the Apollo banner and department shortcuts. */
export default function Hero({ onPickDepartment, onAsk }) {
  return (
    <div className="hero">
      <section className="hero-banner">
        <div className="hero-copy">
          <span className="hero-kicker">Apollo Pipes Ltd · Internal</span>
          <h1>APL-AI-Platform</h1>
          <p>Your company knowledge assistant. Ask about IT, HR, plant quantities and products — every answer
             comes from Apollo documents, with sources.</p>
        </div>
        <div className="hero-image" role="img" aria-label="Apollo Pipes CPVC-X campaign banner" />
      </section>

      <h2 className="hero-sub">Choose a department</h2>
      <div className="dept-grid">
        {DEPARTMENTS.map((d) => {
          const Icon = d.icon;
          return (
            <div key={d.id} className="dept-card" style={{ "--chip": d.color }}>
              <button type="button" className="dept-card-head" onClick={() => onPickDepartment(d.id)}>
                <span className="menu-icon" style={{ background: d.color }}><Icon size={18} /></span>
                <span>
                  <strong>{d.label}</strong>
                  <small>{d.description}</small>
                </span>
              </button>
              {d.samples.map((q) => (
                <button type="button" key={q} className="sample" onClick={() => onAsk(q, d.id)}>
                  <span>{q}</span> <ArrowRight size={14} />
                </button>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
