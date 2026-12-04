import type { ViewProps } from "./worksheet-stage";
import { ProblemsView } from "./ProblemsStage";
import { FrameView } from "./FrameStage";
import { DocumentView } from "./DocumentStage";
import "./styles/flow.css";
import "./styles/problems.css";

export type { Stage, ViewProps } from "./worksheet-stage";

export function WorksheetView(props: ViewProps) {
  switch (props.stage) {
    case "problems": return <ProblemsView {...props} />;
    case "frame": return <FrameView {...props} />;
    case "document": return <DocumentView {...props} />;
    default: {
      const unreachable: never = props.stage;
      return unreachable;
    }
  }
}
