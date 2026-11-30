import { ResultCard } from '../components/Analysis.jsx';
import { Empty, ErrorState, Loader } from '../components/ui.jsx';
import { publicApi } from '../lib/api.js';
import { useLoad } from '../lib/hooks.js';
import { presentAnalysis } from '../lib/presentation.js';

// Cuántos desmentidos se piden (el endpoint admite hasta 20).
const LIMIT = 12;

// Noticias que un administrador confirmó como falsas, las más consultadas primero.
export default function Refuted() {
  const { data, error, loading, reload } = useLoad(
    (signal) => publicApi(`/publico/desmentidos?limite=${LIMIT}`, { signal }),
    [],
  );
  const items = data?.elementos ?? [];

  return (
    <div className="shell">
      <header className="page-head">
        <h1 className="display h-page" style={{ margin: '8px 0 10px' }}>Desmentidos recientes</h1>
        <span className="label">Noticias falsas confirmadas por un administrador · últimos 30 días</span>
      </header>

      {loading && <Loader code="Recuperando registros" label="Cargando los desmentidos" rows={2} />}
      {error && <ErrorState error={error} onRetry={reload} />}
      {!loading && !error && items.length === 0 && (
        <Empty title="Aún no hay desmentidos recientes">
          Aquí aparecen las noticias que un administrador confirmó como falsas y que se consultaron en los últimos 30 días.
        </Empty>
      )}
      {items.length > 0 && (
        <div className="cards boot" style={{ marginTop: 24 }}>
          {items.map((item) => (
            <ResultCard key={item.id} view={presentAnalysis(item)} to={`/resultados/${item.id}`} />
          ))}
        </div>
      )}
    </div>
  );
}
