// Copyright 2020 The Tilt Brush Authors
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// Port of Open Brush's Assets/Shaders/Darken.shader

precision mediump float;

out vec4 fragColor;

uniform float u_AlphaMultiply;
uniform float u_EdgeFadeoff;

in vec4 v_color;
in vec2 v_texcoord0;

void main() {
  // The brush fades the ends of the stroke. This fades its sides.
  float edgeFade = clamp(min(v_texcoord0.y, 1.0 - v_texcoord0.y) / u_EdgeFadeoff, 0.0, 1.0);
  float k = clamp(v_color.a * u_AlphaMultiply * edgeFade, 0.0, 1.0);
  fragColor = vec4(mix(vec3(1.0), v_color.rgb, k), 1.0);
}
