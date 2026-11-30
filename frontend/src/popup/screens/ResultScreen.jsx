import { presentResult } from '../result-presentation.js';
import AgreementVote from '../components/AgreementVote.jsx';
import HighlightedText from '../components/HighlightedText.jsx';
import ResultGaugePanel from '../components/ResultGaugePanel.jsx';
import ResultInsights from '../components/ResultInsights.jsx';
import ScreenHeader, { ChevronIcon } from '../components/ScreenHeader.jsx';

export default function ResultScreen({ result, url, text, onBack, onBreakdown, onStartOver, clearing, error }) {
  const { percentage, level, hasBreakdown } = presentResult(result);

  return <section className="flex flex-1 flex-col">
    <ScreenHeader title="Resultado del análisis" backLabel="Volver al texto" onBack={onBack} />

    <div className="result-stack mt-5">
      <ResultGaugePanel level={level} percentage={percentage} />
      <ResultInsights result={result} level={level} url={url} text={text} />

      <HighlightedText analysisId={result?.id} />

      {hasBreakdown && <button type="button" className="result-detail" onClick={onBreakdown}>
        <span>Ver desglose por modelo</span>
        <ChevronIcon />
      </button>}

      <AgreementVote analysisId={result?.id} />
    </div>

    <div className="mt-auto pt-8">
      {error && <p className="hud-alert mb-3 text-[12px] leading-[18px]" role="alert">{error}</p>}
      <button type="button" className="primary-button" onClick={onStartOver} disabled={clearing}>{clearing ? 'Preparando nueva selección…' : 'Escoger otro texto'}</button>
    </div>
  </section>;
}
