import { Check } from "lucide-react";

type Stage = { key: string; title: string; complete: boolean };

export default function Phase2OnboardingSteps({ stages, label = "E-invoicing setup progress" }: { stages: Stage[]; label?: string }) {
  const current = stages.findIndex(stage => !stage.complete);
  return <ol className="ui-v2-zatca-onboarding__steps" aria-label={label}>
    {stages.map((stage, index) => <li key={stage.key} data-state={stage.complete ? "complete" : index === current ? "current" : "waiting"} aria-current={index === current ? "step" : undefined}>
      <span>{stage.complete ? <Check size={16} aria-label="Complete" /> : index + 1}</span>
      <div><strong>{stage.title}</strong><small>{stage.complete ? "Complete" : index === current ? "Your next step" : "Coming next"}</small></div>
    </li>)}
  </ol>;
}
