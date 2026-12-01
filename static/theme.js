// Applied before first paint so pages never flash the wrong theme. Dark is the default.
document.documentElement.dataset.theme = localStorage.getItem('formant.theme') === 'light' ? 'light' : 'dark';
