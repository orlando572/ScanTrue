import { Link } from 'react-router-dom';
import { ResultCard } from './Analysis.jsx';
import { publicApi } from '../lib/api.js';
import { useLoad } from '../lib/hooks.js';
import { presentAnalysis } from '../lib/presentation.js';

// Los tres análisis más recientes. Cambiar `refreshKey` vuelve a pedirlos (p. ej. al terminar un
// análisis nuevo); mientras llegan los datos, la lista anterior se queda a la vista.
export default function LatestResults({ refreshKey = 0 }) {
  const latest = useLoad((signal) => publicApi('/publico/analisis?limit=3', { signal }), [refreshKey]);
  if (!(latest.data?.elementos?.length > 0)) return null;
  return (
    <section className="section">
      <div className="section-head">
        <h2 className="display h-page">Últimos resultados</h2>
        <Link className="text-link" to="/resultados">Ver todos <span aria-hidden="true">→</span></Link>
      </div>
      <div className="cards boot">
        {latest.data.elementos.map((item) => (
          <ResultCard key={item.id} view={presentAnalysis(item)} to={`/resultados/${item.id}`} />
        ))}
      </div>
    </section>
  );
}
