export function SourceCodeLink() {
  const href = import.meta.env.DEV
    ? 'https://github.com/devgouravmax123/sebi-circular-rag-assistant'
    : `${import.meta.env.BASE_URL}source-code.html`;
  return <a className="source-code-link" href={href} referrerPolicy="no-referrer">Open-source licenses</a>;
}
