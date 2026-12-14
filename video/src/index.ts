import React from "react";
import { Composition, registerRoot } from "remotion";
import { FPS, ToolVideo, duration, type Props } from "./ToolVideo";
import { TourVideo, tourDuration, type TourProps } from "./TourVideo";
import { QUIZ_LEN, QuizReel, RevealReel, SIM_LEN, SimReel, revealLen, type RevealProps } from "./DailyReels";

const defaults: Props = { tool: "pp", steps: [], vw: 430, vh: 932, music: null };

const tourDefaults: TourProps = { scenes: [], vw: 1600, vh: 900, music: null };

const Root: React.FC = () => React.createElement(React.Fragment, null, React.createElement(Composition, {
  id: "ToolVideo", component: ToolVideo as React.FC<Record<string, unknown>>, fps: FPS, width: 1080, height: 1920,
  durationInFrames: duration(0), defaultProps: defaults as unknown as Record<string, unknown>,
  calculateMetadata: ({ props }: { props: Record<string, unknown> }) => ({ durationInFrames: duration((props as unknown as Props).steps.length) }),
}), React.createElement(Composition, {
  id: "TourVideo", component: TourVideo as React.FC<Record<string, unknown>>, fps: FPS, width: 1920, height: 1080,
  durationInFrames: tourDuration([]), defaultProps: tourDefaults as unknown as Record<string, unknown>,
  calculateMetadata: ({ props }: { props: Record<string, unknown> }) => ({ durationInFrames: tourDuration((props as unknown as TourProps).scenes) }),
}), ...([
  ["SimReel", SimReel, SIM_LEN, null], ["QuizReel", QuizReel, QUIZ_LEN, null],
  ["RevealReel", RevealReel, revealLen(5), (props: Record<string, unknown>) => ({ durationInFrames: revealLen((props as unknown as RevealProps).calls.length) })],
] as const).map(([id, component, len, meta]) => React.createElement(Composition, {
  key: id, id, component: component as unknown as React.FC<Record<string, unknown>>, fps: FPS, width: 1080, height: 1920, durationInFrames: len,
  defaultProps: {} as Record<string, unknown>, ...(meta ? { calculateMetadata: ({ props }: { props: Record<string, unknown> }) => meta(props) } : {}),
})));

registerRoot(Root);
