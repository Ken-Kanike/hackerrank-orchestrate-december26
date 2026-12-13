// Motion of the "Eternal ARC" hero, with the timings of the Spline frame, applied to its rendered image:
// the ring drifts 116 units right and tilts (4 s each way), the light above it slides 130 units (50 s each
// way), and the cursor glow trails the pointer. At time zero the picture is exactly the still render.

const VERTEX = 'attribute vec2 a; void main() { gl_Position = vec4(a, 0.0, 1.0); }';
// Coordinates are those of the 1920x1080 design, y down. Only the pixels around the ring follow the ring.
const FRAGMENT = `precision highp float;
uniform sampler2D img; uniform vec2 size; uniform float fit, ring, rays;
void main() {
  vec2 art = vec2(1920.0, 1080.0);
  float zoom = max(size.x / art.x, size.y / art.y);
  vec2 offset = (size - art * zoom) * vec2(fit, 0.5);
  vec2 d = (vec2(gl_FragCoord.x, size.y - gl_FragCoord.y) - offset) / zoom;
  vec2 centre = vec2(970.0, 572.0), u = vec2(0.866, -0.5), v = vec2(0.5, 0.866);
  vec2 q = vec2(dot(d - centre, u), dot(d - centre, v));
  float near = 1.0 - smoothstep(1.0, 1.8, length(q / vec2(720.0, 330.0)));
  vec2 e = d - centre - vec2(116.0 * ring, 0.0);
  float turn = radians(3.0) * ring;
  e = mat2(cos(turn), sin(turn), -sin(turn), cos(turn)) * e;
  e += v * dot(e, v) * (1.0 / (1.0 + 0.1 * ring) - 1.0);
  vec2 source = mix(d, centre + e, near);
  source.x += 130.0 * rays * (1.0 - smoothstep(0.0, 560.0, d.y)) * (1.0 - near);
  gl_FragColor = texture2D(img, source / art);
}`;

export function animate(hero, stage, picture) {
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl', { antialias: false });
  let frame = 0, ready = false, target = null;
  const now = { x: 0, y: 0 };
  const rest = () => ({ x: stage.clientWidth * .62, y: stage.clientHeight * .48 });
  const move = (e) => {
    const box = hero.getBoundingClientRect();
    target = { x: e.clientX - box.left, y: e.clientY - box.top };
    hero.classList.add('near');
  };
  const leave = () => { target = null; hero.classList.remove('near'); };
  hero.addEventListener('pointermove', move);
  hero.addEventListener('pointerleave', leave);

  let uniform, started, last;
  const setup = () => {
    if (!gl) return; // no WebGL: the still picture stays
    const program = gl.createProgram();
    for (const [type, code] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, code);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    for (const [key, value] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR]]) {
      gl.texParameteri(gl.TEXTURE_2D, key, value);
    }
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, picture);
    uniform = Object.fromEntries(['size', 'fit', 'ring', 'rays'].map((n) => [n, gl.getUniformLocation(program, n)]));
    picture.after(canvas);
    ready = true;
  };

  const draw = (time) => {
    frame = requestAnimationFrame(draw);
    if (started === undefined) { started = last = time; Object.assign(now, rest()); }
    const t = still ? 0 : (time - started) / 1000, step = 1 - Math.exp(-(time - last) / 320);
    last = time;
    if (hero.getBoundingClientRect().bottom <= 0) return; // scrolled away
    const to = target || rest();
    now.x += (to.x - now.x) * step;
    now.y += (to.y - now.y) * step;
    stage.style.setProperty('--x', `${now.x}px`);
    stage.style.setProperty('--y', `${now.y}px`);
    if (!ready) return;
    const scale = Math.min(devicePixelRatio, 2), w = Math.round(stage.clientWidth * scale), height = Math.round(stage.clientHeight * scale);
    if (canvas.width !== w || canvas.height !== height) { canvas.width = w; canvas.height = height; gl.viewport(0, 0, w, height); }
    const half = (t / 50) % 2;
    gl.uniform2f(uniform.size, w, height);
    gl.uniform1f(uniform.fit, parseFloat(getComputedStyle(picture).objectPosition) / 100);
    gl.uniform1f(uniform.ring, .5 - .5 * Math.cos(Math.PI * t / 4));
    gl.uniform1f(uniform.rays, half < 1 ? half : 2 - half);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };

  picture.decode().then(setup, () => {});
  frame = requestAnimationFrame(draw);
  return () => {
    cancelAnimationFrame(frame);
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
  };
}
