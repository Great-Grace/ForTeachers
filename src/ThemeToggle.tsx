import { useState } from "react";
import { applyThemeChoice, readThemeChoice } from "./theme";
import type { ThemeChoice } from "./theme";

const choices: readonly { readonly value: ThemeChoice; readonly label: string }[] = [
  { value: "system", label: "시스템" }, { value: "light", label: "밝게" }, { value: "dark", label: "어둡게" },
];

export function ThemeToggle() {
  const [choice, setChoice] = useState<ThemeChoice>(readThemeChoice);
  const choose = (next: ThemeChoice) => { applyThemeChoice(next); setChoice(next); };
  return <fieldset className="segmented theme-toggle"><legend className="sr-only">화면 테마</legend>
    {choices.map((item) => <label key={item.value} className="segment">
      <input type="radio" name="theme" value={item.value} checked={choice === item.value} onChange={() => choose(item.value)} />
      <span>{item.label}</span></label>)}
  </fieldset>;
}
