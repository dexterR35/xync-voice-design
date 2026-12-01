/* Navigation for the host-only training service. */
class TrainingHeader extends HTMLElement {
  connectedCallback() {
    if (this.firstElementChild) return;
    const studio = new URL(this.dataset.studio || 'http://127.0.0.1:7865/', location.href);
    this.innerHTML = '<header><div class="frame nav shared-nav"><a class="brand" aria-label="Xync Voice Design home"><span class="logo" aria-hidden="true"><b></b><b></b><b></b><b></b><b></b></span>Xync Voice Design</a><span class="vline"></span><nav id="workspaceNav" aria-label="Studio workspaces"></nav><span class="engine">Training online</span></div></header>';
    this.querySelector('.brand').href = studio;
    const nav = this.querySelector('nav');
    const links = [
      ['Voice studio', ''], ['Voice design', 'design.html'],
      ['Dubbing', 'dubbing.html'], ['Production', 'production.html'], ['Training', location.href], ['Trash','?view=trash'], ['Connections', 'connections.html'],
    ];
    for (const [name, path] of links) {
      const link = document.createElement('a');
      link.href = new URL(path, studio);
      link.textContent = name;
      if (name === 'Training') link.setAttribute('aria-current','page');
      nav.append(link);
    }
  }
}

customElements.define('studio-header', TrainingHeader);
