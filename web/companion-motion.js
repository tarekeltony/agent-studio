// The cutout stays still at rest. Each gesture moves two local areas, with the rest of the body anchored.
const gestures = {
  claude: [[.64, .30, .25, .23, -.022, .024], [.73, .47, .24, .21, .041, -.033]],
  codex: [[.66, .31, .35, .27, .042, -.039], [.47, .12, .22, .18, -.017, .013]],
  agy: [[.29, .24, .40, .34, .034, .061], [.71, .74, .39, .34, -.032, -.048]],
  hermes: [[.53, .20, .27, .30, -.021, -.048], [.86, .44, .28, .25, .024, -.013]],
  kimi: [[.36, .11, .28, .29, -.030, .017], [.82, .38, .25, .26, .018, -.035]],
  deepseek: [[.76, .22, .45, .38, -.038, .054], [.44, .65, .30, .31, .019, -.036]],
};

const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
const vertex = `
attribute vec2 position;
varying vec2 uv;
void main() {
  uv = vec2(position.x * .5 + .5, .5 - position.y * .5);
  gl_Position = vec4(position, 0., 1.);
}`;
const fragment = `
precision mediump float;
uniform sampler2D previous, current;
uniform vec4 zoneA, zoneB;
uniform vec2 shiftA, shiftB;
uniform float amount, reveal;
varying vec2 uv;
float weight(vec4 zone) {
  return 1. - smoothstep(0., 1., length((uv - zone.xy) / zone.zw));
}
vec4 pixel(sampler2D source, vec2 point) {
  if (min(point.x, point.y) < 0. || max(point.x, point.y) > 1.) return vec4(0.);
  vec4 c = texture2D(source, point);
  return vec4(c.rgb * c.a, c.a);
}
void main() {
  vec2 shift = amount * (weight(zoneA) * shiftA + weight(zoneB) * shiftB);
  vec4 c = mix(pixel(previous, uv + shift * reveal), pixel(current, uv - shift), reveal);
  gl_FragColor = vec4(c.rgb / max(c.a, .001), c.a);
}`;

let rig, previous, sequence = 0, stopGesture;
function buildRig() {
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl', { alpha: true, premultipliedAlpha: false, antialias: false });
  if (!gl) return null;
  const program = gl.createProgram();
  for (const [type, code] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, code);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) return null;
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const pos = gl.getAttribLocation(program, 'position');
  gl.vertexAttribPointer(pos, 2, gl.FLOAT, false, 0, 0);
  gl.enableVertexAttribArray(pos);
  const u = Object.fromEntries(['previous', 'current', 'zoneA', 'zoneB', 'shiftA', 'shiftB', 'amount', 'reveal']
    .map((name) => [name, gl.getUniformLocation(program, name)]));
  gl.uniform1i(u.previous, 0);
  gl.uniform1i(u.current, 1);
  const textures = [gl.createTexture(), gl.createTexture()];
  function upload(slot, image) {
    gl.activeTexture(gl.TEXTURE0 + slot);
    gl.bindTexture(gl.TEXTURE_2D, textures[slot]);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
  }
  return { canvas, gl, u, upload };
}

export async function animateCompanion(art, agent) {
  const run = ++sequence;
  stopGesture?.();
  if (reduced.matches || !gestures[agent] || document.hidden) return;
  const image = art.querySelector('img');
  try {
    await image.decode();
    if (run !== sequence || !art.isConnected || art.closest('[hidden]') || reduced.matches || document.hidden) return;
    if (rig === undefined) rig = buildRig();
    if (!rig || rig.gl.isContextLost()) return;
    const { canvas, gl, u, upload } = rig;
    const from = previous?.agent === agent ? previous.image : image;
    const limit = Math.min(1, 480 / Math.max(image.naturalHeight, image.naturalWidth));
    canvas.width = Math.round(image.naturalWidth * limit);
    canvas.height = Math.round(image.naturalHeight * limit);
    gl.viewport(0, 0, canvas.width, canvas.height);
    upload(0, from);
    upload(1, image);
    const [a, b] = gestures[agent];
    gl.uniform4fv(u.zoneA, a.slice(0, 4));
    gl.uniform4fv(u.zoneB, b.slice(0, 4));
    gl.uniform2fv(u.shiftA, a.slice(4));
    gl.uniform2fv(u.shiftB, b.slice(4));
    previous = { agent, image };
    canvas.className = 'companion-mesh';
    art.append(canvas);
    image.classList.add('gesture-source');
    let frameId, start;
    const finish = () => {
      cancelAnimationFrame(frameId);
      image.classList.remove('gesture-source');
      canvas.remove();
      reduced.removeEventListener('change', finish);
      stopGesture = null;
    };
    stopGesture = finish;
    reduced.addEventListener('change', finish, { once: true });
    const draw = (now) => {
      if (!art.isConnected || art.closest('[hidden]') || gl.isContextLost() || document.hidden) { finish(); return; }
      if (start === undefined) start = now;
      const time = Math.min(1, (now - start) / 1250);
      const transition = Math.min(1, time / .44);
      gl.uniform1f(u.amount, Math.sin(Math.PI * time) ** 2);
      gl.uniform1f(u.reveal, from === image ? 1 : transition * transition * (3 - 2 * transition));
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      if (time < 1) frameId = requestAnimationFrame(draw);
      else finish();
    };
    draw(performance.now());
  } catch (_) {
    // A missing image or unavailable graphics context leaves the regular image in place.
    stopGesture?.();
  }
}
