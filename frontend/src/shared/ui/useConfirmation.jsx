import {useId, useLayoutEffect, useRef, useState} from 'react';
import {createPortal} from 'react-dom';

export default function useConfirmation() {
  const id = useId();
  const dialog = useRef(null);
  const pending = useRef(null);
  const [message, setMessage] = useState('');

  function ask(text) {
    if (pending.current) return Promise.resolve(false);
    if (typeof dialog.current?.showModal !== 'function') {
      return Promise.resolve(window.confirm(text));
    }
    return new Promise(resolve => {
      pending.current = resolve;
      setMessage(text);
    });
  }

  function finish(approved) {
    const resolve = pending.current;
    if (!resolve) return;
    pending.current = null;
    dialog.current.close();
    setMessage('');
    resolve(approved);
  }

  useLayoutEffect(() => {
    if (message && pending.current) dialog.current.showModal();
  }, [message]);

  useLayoutEffect(() => () => {
    pending.current?.(false);
    pending.current = null;
  }, []);

  const confirmation = createPortal(
    <dialog ref={dialog} className="warehouse-confirm" aria-labelledby={id}
      aria-describedby={id + '-message'}
      onCancel={event => { event.preventDefault(); finish(false); }}>
      <h2 id={id}>Xác nhận thao tác</h2>
      <p id={id + '-message'}>{message}</p>
      <div>
        <button type="button" className="secondary" onClick={() => finish(false)}>Quay lại</button>
        <button type="button" onClick={() => finish(true)}>Xác nhận</button>
      </div>
    </dialog>, document.body
  );
  return [ask, confirmation];
}
