import React from "react";
import { Composition } from "remotion";
import { Film, total } from "./Film";
import { FPS } from "./lib";

export const Root: React.FC = () => (
  <Composition id="Film" component={Film} durationInFrames={Math.round(total * FPS)} fps={FPS} width={1920} height={1080} />
);
