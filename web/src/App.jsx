import { useEffect } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import VectorField from './components/VectorField.jsx';
import { SiteFooter, SiteHeader } from './components/Shell.jsx';
import { useHealth } from './lib/hooks.js';
import Analyze from './pages/Analyze.jsx';
import Home from './pages/Home.jsx';
import Refuted from './pages/Refuted.jsx';
import Results from './pages/Results.jsx';
import ResultDetail from './pages/ResultDetail.jsx';
import AdminLayout from './pages/admin/AdminLayout.jsx';
import Dashboard from './pages/admin/Dashboard.jsx';
import Cases from './pages/admin/Cases.jsx';
import Datasets from './pages/admin/Datasets.jsx';
import Models from './pages/admin/Models.jsx';
import Training from './pages/admin/Training.jsx';
import Calibration from './pages/admin/Calibration.jsx';
import Llm from './pages/admin/Llm.jsx';

export default function App() {
  const { pathname } = useLocation();
  const health = useHealth();
  const admin = pathname.startsWith('/admin');

  // Cada página empieza arriba; los filtros cambian la consulta, no la ruta.
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);

  return (
    <>
      {/* En las páginas de lectura el fondo baja de intensidad para no competir con el texto. */}
      <VectorField dim={pathname !== '/'} />
      <div className="scanlines" aria-hidden="true" />
      <div className={`app${admin ? ' admin' : ''}`}>
        <SiteHeader health={health} />
        <main>
          <Routes>
            <Route path="/" element={<Home health={health} />} />
            <Route path="/analizar" element={<Analyze health={health} />} />
            <Route path="/resultados" element={<Results />} />
            <Route path="/resultados/:id" element={<ResultDetail />} />
            <Route path="/desmentidos" element={<Refuted />} />
            <Route path="/admin" element={<AdminLayout />}>
              <Route index element={<Dashboard />} />
              <Route path="casos" element={<Cases />} />
              <Route path="datasets" element={<Datasets />} />
              <Route path="entrenamiento" element={<Training />} />
              <Route path="calibracion" element={<Calibration />} />
              <Route path="modelos" element={<Models />} />
              <Route path="verificacion-ia" element={<Llm />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
        <SiteFooter />
      </div>
    </>
  );
}
