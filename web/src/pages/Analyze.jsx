import { useState } from 'react';
import AnalyzeBox from '../components/AnalyzeBox.jsx';
import LatestResults from '../components/LatestResults.jsx';

export default function Analyze({ health }) {
  // Cada análisis terminado cambia la clave y la lista de últimos resultados se vuelve a pedir.
  const [analyses, setAnalyses] = useState(0);
  return (
    <div className="shell">
      <header className="page-head">
        <h1 className="display h-page" style={{ margin: '8px 0 10px' }}>Analiza una noticia</h1>
      </header>
      <AnalyzeBox health={health} onDone={() => setAnalyses((count) => count + 1)} />
      <LatestResults refreshKey={analyses} />
    </div>
  );
}
