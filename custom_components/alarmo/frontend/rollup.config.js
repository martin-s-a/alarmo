import resolve from '@rollup/plugin-node-resolve';
import typescript from '@rollup/plugin-typescript';
import json from '@rollup/plugin-json';
import terser from '@rollup/plugin-terser';
import { visualizer } from 'rollup-plugin-visualizer';

export default {
  input: 'src/alarm-panel.ts',
  output: {
    dir: 'dist',
    format: 'esm',
    sourcemap: false,
    // terser keeps /*! */ comments, so the notice reaches dist/alarm-panel.js
    banner: '/*! Modified by Minordomo, 2026: users linked to Home Assistant accounts manage users and codes. Based on Alarmo (nielsfaber/alarmo), Apache-2.0. */',
  },
  plugins: [
    resolve({ browser: true }),
    typescript(),
    json(),
    //visualizer({ open: true }),
    terser()
  ],
  context: 'window'
};
