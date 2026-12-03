(function () {
  'use strict';

  // Masks use coordinates in the original garden image, so they follow cover crops.
  const vertexSource = `
    attribute vec2 a_position;
    varying vec2 v_uv;
    void main() {
      v_uv = vec2(a_position.x * .5 + .5, .5 - a_position.y * .5);
      gl_Position = vec4(a_position, 0., 1.);
    }
  `;
  const fragmentSource = `
    precision highp float;
    uniform sampler2D u_image;
    uniform vec4 u_crop;
    uniform float u_time;
    varying vec2 v_uv;

    float ellipse(vec2 p, vec2 center, vec2 radius) {
      return 1. - smoothstep(.65, 1., length((p - center) / radius));
    }

    void main() {
      vec2 p = v_uv * u_crop.xy + u_crop.zw;
      float t = u_time;
      float lake = ellipse(p, vec2(.087, .551), vec2(.105, .037));
      lake = max(lake, ellipse(p, vec2(.281, .530), vec2(.085, .018)));

      // Keep the bridge, pond banks and pavilion outside the moving water.
      float arch = .716 - .076 * exp(-pow((p.x - .414) / .071, 2.));
      float bank = .716 + .18 * smoothstep(.48, .66, p.x);
      float top = max(arch, bank);
      float bottom = .867 - 2.25 * pow(p.x - .42, 2.);
      float pond = smoothstep(top + .008, top + .023, p.y);
      pond *= 1. - smoothstep(bottom - .018, bottom, p.y);
      pond *= smoothstep(.185, .21, p.x) * (1. - smoothstep(.61, .65, p.x));
      float water = max(lake, pond);

      vec3 original = texture2D(u_image, p).rgb;
      float falls = ellipse(p, vec2(.437, .451), vec2(.018, .058));
      falls *= smoothstep(.015, .12, original.b - original.r);
      falls *= smoothstep(.35, .65, original.g);
      float foliage = ellipse(p, vec2(.095, .008), vec2(.15, .090));
      foliage = max(foliage, ellipse(p, vec2(.374, .025), vec2(.145, .085)));
      foliage = max(foliage, ellipse(p, vec2(.467, .127), vec2(.095, .073)));
      foliage = max(foliage, ellipse(p, vec2(.625, .225), vec2(.046, .157)));
      foliage = max(foliage, ellipse(p, vec2(.951, .135), vec2(.052, .157)));
      foliage = max(foliage, ellipse(p, vec2(.024, .803), vec2(.072, .183)));
      foliage = max(foliage, ellipse(p, vec2(.936, .910), vec2(.086, .130)));

      vec2 offset = vec2(0.);
      offset.x += water * (.0037 * sin(p.y * 190. + t * 2.1)
                          + .0016 * sin(p.x * 85. - p.y * 92. + t * 1.35));
      offset.y += water * .0019 * sin(p.y * 270. - t * 2.65 + p.x * 32.);
      offset.x += foliage * .0035 * sin(t * 1.15 + p.y * 12. + p.x * 9.);
      offset.y += foliage * .0013 * sin(t * .9 + p.x * 17.);
      offset.y += falls * .003 * sin(p.y * 145. - t * 5.2);

      vec3 color = texture2D(u_image, clamp(p + offset, .001, .999)).rgb;
      float sparkle = sin(p.y * 345. - t * 3.4 + sin(p.x * 80. + t));
      color += water * .018 * sparkle * vec3(1., .91, .65);
      color += falls * .065 * sin(p.y * 280. - t * 8.) * vec3(.8, .95, 1.);
      gl_FragColor = vec4(clamp(color, 0., 1.), 1.);
    }
  `;

  window.createVoiceGardenScene = function (host) {
    const canvas = document.createElement('canvas');
    canvas.className = 'voice-scene__canvas';
    canvas.setAttribute('aria-hidden', 'true');
    host.appendChild(canvas);
    const gl = canvas.getContext('webgl', { alpha: false, antialias: false, depth: false, stencil: false });
    const image = new Image();
    let active = false;
    let ready = false;
    let disposed = false;
    let frame = 0;
    let lastFrame = 0;
    let time = 0;
    let program;
    let buffer;
    let texture;
    let cropLocation;
    let timeLocation;
    let imageWidth = 1;
    let imageHeight = 1;
    const shaders = [];

    function setState(state) {
      host.dataset.motionState = state;
    }

    function stop() {
      cancelAnimationFrame(frame);
      frame = 0;
      lastFrame = 0;
    }

    function fallback() {
      ready = false;
      stop();
      setState('fallback');
    }

    function compile(type, source) {
      const shader = gl.createShader(type);
      shaders.push(shader);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error('Garden shader unavailable');
      return shader;
    }

    function resize() {
      if (!ready) return;
      const width = Math.max(1, host.clientWidth);
      const height = Math.max(1, host.clientHeight);
      const limit = width <= 600 ? 900 : 1600;
      const ratio = Math.min(window.devicePixelRatio || 1, 1.25, limit / Math.max(width, height));
      canvas.width = Math.max(1, Math.round(width * ratio));
      canvas.height = Math.max(1, Math.round(height * ratio));
      gl.viewport(0, 0, canvas.width, canvas.height);
      const scale = Math.max(width / imageWidth, height / imageHeight);
      const x = width / (imageWidth * scale);
      const y = height / (imageHeight * scale);
      const position = getComputedStyle(host.parentElement).backgroundPosition.split(' ');
      const alignX = (parseFloat(position[0]) || 0) / 100;
      const alignY = (parseFloat(position[1]) || 0) / 100;
      gl.uniform4f(cropLocation, x, y, (1 - x) * alignX, (1 - y) * alignY);
      draw();
    }

    function draw() {
      gl.uniform1f(timeLocation, time);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    }

    function tick(now) {
      frame = 0;
      if (!active || !ready || disposed) return;
      if (!lastFrame || now - lastFrame >= 1000 / 30) {
        if (lastFrame) time += Math.min((now - lastFrame) / 1000, .1);
        lastFrame = now;
        draw();
      }
      frame = requestAnimationFrame(tick);
    }

    function setActive(value) {
      active = Boolean(value);
      stop();
      if (!ready || disposed) return;
      setState(active ? 'running' : 'paused');
      if (active) frame = requestAnimationFrame(tick);
    }

    function initialize() {
      if (disposed || !gl) return;
      try {
        program = gl.createProgram();
        gl.attachShader(program, compile(gl.VERTEX_SHADER, vertexSource));
        gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fragmentSource));
        gl.linkProgram(program);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('Garden program unavailable');
        gl.useProgram(program);
        buffer = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
        const position = gl.getAttribLocation(program, 'a_position');
        gl.enableVertexAttribArray(position);
        gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
        texture = gl.createTexture();
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
        gl.uniform1i(gl.getUniformLocation(program, 'u_image'), 0);
        cropLocation = gl.getUniformLocation(program, 'u_crop');
        timeLocation = gl.getUniformLocation(program, 'u_time');
        ready = true;
        resize();
        setActive(active);
      } catch (_) {
        fallback();
      }
    }

    function contextLost(event) {
      event.preventDefault();
      fallback();
    }

    function destroy() {
      disposed = true;
      stop();
      window.removeEventListener('resize', resize);
      canvas.removeEventListener('webglcontextlost', contextLost);
      canvas.removeEventListener('webglcontextrestored', initialize);
      image.onload = image.onerror = null;
      if (gl && !gl.isContextLost()) {
        gl.deleteTexture(texture);
        gl.deleteBuffer(buffer);
        gl.deleteProgram(program);
        shaders.forEach(shader => gl.deleteShader(shader));
      }
      canvas.remove();
    }

    setState('loading');
    if (gl) {
      canvas.addEventListener('webglcontextlost', contextLost);
      canvas.addEventListener('webglcontextrestored', initialize);
      window.addEventListener('resize', resize, { passive: true });
      image.onload = function () {
        imageWidth = image.naturalWidth;
        imageHeight = image.naturalHeight;
        initialize();
      };
      image.onerror = fallback;
      image.src = '/static/pictures/voice_atelier.png?v=garden';
    } else {
      fallback();
    }
    return { setActive, destroy };
  };
}());
