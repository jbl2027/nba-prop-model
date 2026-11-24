import React from "react";
import { Composition, registerRoot } from "remotion";
import { FPS, ToolVideo, duration, type Props } from "./ToolVideo";
import { TourVideo, tourDuration, type TourProps } from "./TourVideo";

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
}));

registerRoot(Root);
