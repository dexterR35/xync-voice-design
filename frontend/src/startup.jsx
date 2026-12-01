import {useEffect, useLayoutEffect, useRef, useState} from 'react';

export function BrandMark() {
  return <span className="brand-icon" aria-hidden="true"><span className="brand-bars">
    {[8, 15, 21, 12, 7].map((height, index) => <i key={index} style={{height, animationDelay: (index * -0.14) + 's'}}/>)}
  </span></span>;
}

const visitKey = 'formant.openedWorkspace';

export function Startup({ready}) {
  const [visible, setVisible] = useState(() => !sessionStorage.getItem(visitKey));
  const [minimumMet, setMinimumMet] = useState(false);
  const [slow, setSlow] = useState(false);
  const dialog = useRef(null);

  useLayoutEffect(() => {
    if (visible) dialog.current.showModal();
  }, [visible]);

  useEffect(() => {
    if (!visible) return;
    const minimum = setTimeout(() => setMinimumMet(true), 1500);
    const escape = setTimeout(() => setSlow(true), 12000);
    return () => { clearTimeout(minimum); clearTimeout(escape); };
  }, [visible]);

  function finish() {
    dialog.current?.close();
    sessionStorage.setItem(visitKey, '1');
    setVisible(false);
  }
  useEffect(() => {
    if (visible && minimumMet && ready) finish();
  }, [visible, minimumMet, ready]);

  if (!visible) return null;
  return <dialog ref={dialog} className="startup-screen" aria-label="Opening Xync Voice Design" onCancel={event => event.preventDefault()}>
    <div className="startup-content"><BrandMark/><strong>Xync Voice Design</strong>
      <p role="status">{slow ? 'The workspace is taking longer to load.' : 'Opening your workspace…'}</p>
      {slow && <button type="button" className="button secondary" onClick={finish}>Open workspace</button>}
    </div>
  </dialog>;
}
