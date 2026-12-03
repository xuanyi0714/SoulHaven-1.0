(function () {
  'use strict';
  const root = document.documentElement;
  const scene = document.querySelector('.voice-scene');
  if (!scene) return;
  const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
  const view = document.createElement('div');
  view.className = 'voice-scene__view';
  let garden;
  let pageActive = true;
  const light = document.createElement('div');
  light.className = 'voice-scene__light';
  const motes = document.createElement('div');
  motes.className = 'voice-scene__motes';
  for (let i = 0; i < 8; i += 1) {
    const mote = document.createElement('i');
    mote.style.setProperty('--x', (12 + (i * 31) % 80) + '%');
    mote.style.setProperty('--y', (15 + (i * 23) % 65) + '%');
    mote.style.setProperty('--duration', (12 + i * 2) + 's');
    mote.style.setProperty('--delay', (-i * 3) + 's');
    motes.appendChild(mote);
  }
  const petals = document.createElement('div');
  petals.className = 'voice-scene__petals';
  for (let i = 0; i < 12; i += 1) {
    const petal = document.createElement('i');
    petal.style.setProperty('--x', (10 + (i * 19) % 85) + '%');
    petal.style.setProperty('--size', (11 + i % 4 * 3) + 'px');
    petal.style.setProperty('--drift', (-100 - i % 4 * 34) + 'px');
    petal.style.setProperty('--duration', (10 + i % 5 * 2) + 's');
    petal.style.setProperty('--delay', (-i * 2.7) + 's');
    petals.appendChild(petal);
  }
  scene.append(view, light, motes, petals);

  function finishEntrance() {
    root.classList.add('voice-entrance-complete');
  }

  function updateMotion() {
    const active = pageActive && !document.hidden && !preference.matches;
    root.classList.toggle('voice-motion-paused', !active);
    if (!garden && active && window.createVoiceGardenScene) garden = window.createVoiceGardenScene(view);
    if (garden) garden.setActive(active);
    if (preference.matches) finishEntrance();
  }

  document.addEventListener('visibilitychange', updateMotion);
  window.addEventListener('pagehide', () => { pageActive = false; updateMotion(); });
  window.addEventListener('pageshow', () => { pageActive = true; updateMotion(); });
  window.addEventListener('keydown', event => { if (event.key === 'Escape') finishEntrance(); });
  document.addEventListener('pointerdown', event => { if (event.button === 0) finishEntrance(); });
  preference.addEventListener('change', updateMotion);
  updateMotion();
}());
