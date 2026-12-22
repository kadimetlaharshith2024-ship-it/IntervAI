import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  Award,
  CheckCircle2,
  AlertTriangle,
  RotateCw,
  LayoutDashboard,
  BrainCircuit,
  Compass,
  ChevronDown,
  ChevronUp,
  Loader2,
  AlertCircle,
  FileText
} from 'lucide-react';
import {
  getSessionScorecard,
  getSessionKnowledgeState,
  getSessionKnowledgeGaps,
  retrySessionEvaluation,
} from '../api/interview';
import { getSessionLearningSummary } from '../api/learning';
import { Button, Badge, Card, CardHeader, CardTitle, CardContent } from './ui';

function getScoreTier(score) {
  if (score === null || score === undefined) {
    return { label: 'Incomplete', variant: 'neutral' };
  }
  if (score >= 85) return { label: 'Exceptional (85+)', variant: 'emerald' };
  if (score >= 70) return { label: 'Strong Mastery (70+)', variant: 'indigo' };
  if (score >= 55) return { label: 'Proficient (55+)', variant: 'amber' };
  return { label: 'Needs Development (<55)', variant: 'rose' };
}

export default function InterviewScorecard({ sessionId, onRestart }) {
  const [scorecard, setScorecard] = useState(null);
  const [knowledgeState, setKnowledgeState] = useState(null);
  const [knowledgeGaps, setKnowledgeGaps] = useState([]);
  const [learningSummary, setLearningSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [retrying, setRetrying] = useState(false);
  const [expandedAnswers, setExpandedAnswers] = useState({});

  const fetchScorecardData = async (isPoll = false) => {
    if (!isPoll) {
      setLoading(true);
      setError(null);
    }
    try {
      const scorecardData = await getSessionScorecard(sessionId);
      setScorecard(scorecardData);

      if (scorecardData.status === 'COMPLETED' || scorecardData.status === 'ENDED') {
        const [ksData, gapsData, learnData] = await Promise.all([
          getSessionKnowledgeState(sessionId).catch(() => null),
          getSessionKnowledgeGaps(sessionId).catch(() => []),
          getSessionLearningSummary(sessionId).catch(() => null),
        ]);
        setKnowledgeState(ksData);
        setKnowledgeGaps(gapsData || []);
        setLearningSummary(learnData);
      }
    } catch (err) {
      if (!isPoll) {
        setError(err.message || 'Failed to load session scorecard.');
      }
    } finally {
      if (!isPoll) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    if (sessionId) {
      fetchScorecardData(false);
    }
  }, [sessionId]);

  useEffect(() => {
    if (!sessionId || scorecard?.status !== 'EVALUATING') return undefined;
    const timer = setInterval(() => {
      fetchScorecardData(true);
    }, 2000);
    return () => clearInterval(timer);
  }, [sessionId, scorecard?.status]);

  const handleRetryEvaluation = async () => {
    if (retrying) return;
    setRetrying(true);
    setError(null);
    try {
      const updated = await retrySessionEvaluation(sessionId);
      setScorecard(updated);
    } catch (err) {
      setError(err.message || 'Unable to retry evaluation.');
    } finally {
      setRetrying(false);
    }
  };

  const toggleAnswerExpand = (index) => {
    setExpandedAnswers((prev) => ({
      ...prev,
      [index]: !prev[index],
    }));
  };

  if (loading) {
    return (
      <div className="py-24 text-center space-y-4 animate-fadeIn">
        <Loader2 className="w-10 h-10 text-indigo-600 dark:text-indigo-400 animate-spin mx-auto" />
        <div className="space-y-1">
          <p className="text-sm font-bold text-slate-900 dark:text-white">
            Loading Scorecard...
          </p>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Fetching your evaluation status and rubric breakdown.
          </p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <Card className="p-8 border-rose-200 dark:border-rose-500/30 text-center space-y-4 max-w-xl mx-auto my-12 animate-fadeIn">
        <AlertCircle className="w-8 h-8 text-rose-500 mx-auto" />
        <div>
          <h3 className="text-base font-bold text-slate-900 dark:text-white">
            Scorecard Synthesis Notice
          </h3>
          <p className="text-xs text-rose-600 dark:text-rose-400 mt-1">{error}</p>
        </div>
        <div className="pt-2">
          <Button variant="outline" size="sm" iconLeft={RotateCw} onClick={fetchScorecardData}>
            Retry Loading Scorecard
          </Button>
        </div>
      </Card>
    );
  }

  if (!scorecard) return null;

  const answers = scorecard.answers || [];
  const totalToScore = scorecard.answered_count || answers.length || scorecard.total_questions || 0;
  const evaluatedCount = scorecard.evaluated_count ?? scorecard.completed_questions ?? 0;

  if (scorecard.status === 'EVALUATING') {
    const pct = totalToScore > 0 ? Math.min(100, Math.round((evaluatedCount / totalToScore) * 100)) : 0;
    return (
      <Card className="p-10 text-center space-y-5 max-w-lg mx-auto my-12 animate-fadeIn">
        <Loader2 className="w-10 h-10 text-indigo-600 dark:text-indigo-400 animate-spin mx-auto" />
        <div className="space-y-1.5">
          <h2 className="text-lg font-bold text-slate-900 dark:text-white">
            Evaluating your answers... {evaluatedCount} of {totalToScore}
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Scoring your responses in parallel against the 6-criteria rubric. This page updates automatically.
          </p>
        </div>
        <div className="w-full h-2 bg-slate-200 dark:bg-[#1D2333] rounded-full overflow-hidden">
          <div
            className="h-full bg-indigo-600 dark:bg-indigo-500 rounded-full transition-all duration-300"
            style={{ width: `${pct}%` }}
          />
        </div>
      </Card>
    );
  }

  if (scorecard.status === 'ABANDONED') {
    return (
      <Card className="p-8 text-center space-y-4 max-w-lg mx-auto my-12 animate-fadeIn">
        <AlertCircle className="w-8 h-8 text-amber-500 mx-auto" />
        <div className="space-y-1">
          <h2 className="text-lg font-bold text-slate-900 dark:text-white">
            Interview Ended Early
          </h2>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Fewer than 4 questions were answered, so this session was marked ABANDONED without scoring or changing your difficulty level.
          </p>
        </div>
        <div className="pt-2">
          <Button variant="primary" size="sm" iconLeft={RotateCw} onClick={onRestart || (() => (window.location.href = '/interview'))}>
            Start a New Interview
          </Button>
        </div>
      </Card>
    );
  }

  const hasFailedAnswers = scorecard.status === 'EVALUATION_FAILED' || (scorecard.failed_count || 0) > 0;

  // Derive fallback knowledge gaps from evaluated answer feedback when the knowledge-gaps endpoint is empty
  const derivedGaps =
    knowledgeGaps.length > 0
      ? knowledgeGaps
      : answers
          .filter((a) => a.status === 'EVALUATED' && ((a.overall_score ?? 100) < 75 || (a.feedback?.missing_concepts?.length || 0) > 0))
          .map((a, idx) => ({
            gap_id: a.answer_id || `gap-${idx}`,
            topic: `Question ${a.slot_position || idx + 1}`,
            severity: (a.overall_score ?? 0) < 50 ? 'HIGH' : 'MEDIUM',
            description:
              a.feedback?.missing_concepts?.length > 0
                ? `Missing concepts: ${a.feedback.missing_concepts.join(', ')}`
                : (a.feedback?.weaknesses?.[0] || a.feedback?.summary || 'Review this topic and add more depth.'),
            evidence_or_feedback: a.feedback?.key_takeaways || null,
          }));

  const overallScore =
    scorecard.overall_score !== null && scorecard.overall_score !== undefined
      ? Math.round(scorecard.overall_score)
      : null;

  const tier = getScoreTier(overallScore);

  const evaluatedAnswers = answers.filter((a) => a.scores);

  const rubricDimensions = [
    { key: 'technical_accuracy', label: 'Technical Accuracy' },
    { key: 'conceptual_understanding', label: 'Conceptual Understanding' },
    { key: 'completeness', label: 'Completeness' },
    { key: 'depth_and_specificity', label: 'Depth & Specificity' },
    { key: 'practical_reasoning', label: 'Practical Reasoning' },
    { key: 'evidence_alignment', label: 'Resume Evidence Alignment' },
  ];

  const dimensionAverages = rubricDimensions.map(({ key, label }) => {
    if (evaluatedAnswers.length === 0) return { key, label, avg: null };
    const total = evaluatedAnswers.reduce((sum, ans) => sum + (ans.scores[key] || 0), 0);
    return { key, label, avg: Math.round(total / evaluatedAnswers.length) };
  });

  return (
    <div className="space-y-8 animate-fadeIn max-w-5xl mx-auto pb-16">
      {/* Evaluation Failure Banner with Retry */}
      {hasFailedAnswers && (
        <Card className="p-5 border-rose-200 dark:border-rose-500/30 bg-rose-50/70 dark:bg-rose-500/10 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-rose-600 dark:text-rose-400 flex-shrink-0 mt-0.5" />
            <div className="space-y-1">
              <p className="text-sm font-bold text-rose-900 dark:text-rose-200">
                Some answers could not be scored ({scorecard.failed_count || 0} failed)
              </p>
              <p className="text-xs text-rose-700 dark:text-rose-300">
                Already scored answers are saved. Retry evaluation to finish scoring the failed responses and unlock your level update.
              </p>
            </div>
          </div>
          <Button
            variant="primary"
            size="sm"
            iconLeft={RotateCw}
            isLoading={retrying}
            disabled={retrying}
            onClick={handleRetryEvaluation}
          >
            Retry evaluation
          </Button>
        </Card>
      )}

      {/* Top Banner */}
      <Card className="p-6 sm:p-8 overflow-hidden relative">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2">
              <Badge variant={hasFailedAnswers ? 'rose' : 'emerald'} size="sm" icon={hasFailedAnswers ? AlertTriangle : CheckCircle2}>
                Interview Concluded • {scorecard.status}
              </Badge>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight text-slate-900 dark:text-white">
              Technical Interview Scorecard
            </h1>
            <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-400 max-w-2xl leading-relaxed">
              Your complete rubric performance breakdown, strengths, knowledge gaps, and recommended topics to practise.
            </p>
          </div>

          {/* Overall Score Highlight */}
          <div className="flex items-center gap-4 bg-slate-50 dark:bg-[#0E1118] border border-slate-200/80 dark:border-[#1E2535] p-4.5 rounded-2xl flex-shrink-0">
            <div className="text-center">
              <div className="text-3xl sm:text-4xl font-black tracking-tight text-slate-900 dark:text-white font-mono">
                {overallScore !== null ? overallScore : '—'}
                <span className="text-xs text-slate-500 dark:text-slate-400 font-normal ml-0.5">/100</span>
              </div>
              <div className="mt-1.5">
                <Badge variant={tier.variant} size="sm">
                  {tier.label}
                </Badge>
              </div>
            </div>
            <div className="border-l border-slate-200 dark:border-[#232B3D] pl-4 space-y-1 text-xs text-slate-600 dark:text-slate-400">
              <div>
                Evaluated:{' '}
                <span className="font-bold text-slate-900 dark:text-slate-100 font-mono">
                  {scorecard.completed_questions}
                </span>
              </div>
              <div>
                Total Turns:{' '}
                <span className="font-bold text-slate-900 dark:text-slate-100 font-mono">
                  {scorecard.total_questions}
                </span>
              </div>
            </div>
          </div>
        </div>
      </Card>

      {/* Grid: Rubric Dimensions Breakdown + Knowledge Gaps */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Rubric Dimensions */}
        <Card className="p-6 space-y-5">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-[#1E2533] pb-3">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <Award className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <span>6-Dimensional Rubric Performance</span>
            </h2>
            <span className="text-[11px] text-slate-500 dark:text-slate-400 font-medium font-mono">
              Deterministic 0–100 Scale
            </span>
          </div>

          <div className="space-y-3.5">
            {dimensionAverages.map(({ key, label, avg }) => (
              <div key={key} className="space-y-1">
                <div className="flex justify-between text-xs">
                  <span className="text-slate-600 dark:text-slate-400 font-medium">{label}</span>
                  <span className="font-bold text-slate-900 dark:text-slate-100 font-mono">
                    {avg !== null ? `${avg}/100` : '—'}
                  </span>
                </div>
                <div className="w-full h-2 bg-slate-100 dark:bg-[#1D2333] rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      avg === null
                        ? 'bg-slate-300 w-0'
                        : avg >= 80
                        ? 'bg-emerald-500'
                        : avg >= 60
                        ? 'bg-indigo-600 dark:bg-indigo-500'
                        : avg >= 40
                        ? 'bg-amber-500'
                        : 'bg-rose-500'
                    }`}
                    style={{ width: `${avg || 0}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </Card>

        {/* Knowledge Gaps & Priority Focus */}
        <Card className="p-6 space-y-5">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-[#1E2533] pb-3">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <Compass className="w-4 h-4 text-amber-600 dark:text-amber-400" />
              <span>Identified Knowledge Gaps & Priorities</span>
            </h2>
            <Badge variant="amber" size="sm">
              {derivedGaps.length} Gaps Flagged
            </Badge>
          </div>

          {derivedGaps.length === 0 ? (
            <div className="py-10 text-center space-y-2">
              <CheckCircle2 className="w-8 h-8 text-emerald-600 dark:text-emerald-400 mx-auto" />
              <p className="text-xs font-bold text-slate-900 dark:text-white">
                {evaluatedAnswers.length === 0
                  ? 'Knowledge Gaps Pending Evaluation'
                  : 'No Critical Knowledge Gaps Detected'}
              </p>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 max-w-xs mx-auto leading-relaxed">
                {evaluatedAnswers.length === 0
                  ? 'Retry evaluation to generate your rubric scores and topic gaps.'
                  : 'Your answers demonstrated a solid conceptual foundation across tested areas.'}
              </p>
            </div>
          ) : (
            <div className="space-y-3 max-h-80 overflow-y-auto pr-1">
              {derivedGaps.map((gap, idx) => {
                const isHigh = gap.severity === 'HIGH';
                return (
                  <div
                    key={gap.gap_id || idx}
                    className="p-3.5 rounded-xl bg-amber-50/70 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/30 text-xs space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-slate-900 dark:text-slate-100 flex items-center gap-1.5">
                        <AlertTriangle
                          className={`w-3.5 h-3.5 flex-shrink-0 ${
                            isHigh ? 'text-rose-500' : 'text-amber-600 dark:text-amber-400'
                          }`}
                        />
                        <span>{gap.topic}</span>
                      </span>
                      <Badge variant={isHigh ? 'rose' : 'amber'} size="sm">
                        {gap.severity} PRIORITY
                      </Badge>
                    </div>
                    <p className="text-slate-600 dark:text-slate-400 text-[11px] leading-relaxed">
                      {gap.description}
                    </p>
                    {gap.evidence_or_feedback && (
                      <p className="text-slate-500 dark:text-slate-400 text-[11px] italic border-l-2 border-amber-400 dark:border-amber-500 pl-2 mt-1">
                        "{gap.evidence_or_feedback}"
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      </div>

      {/* Candidate Knowledge State Summary */}
      {knowledgeState && knowledgeState.summary && (
        <Card className="p-6 space-y-4">
          <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2 border-b border-slate-100 dark:border-[#1E2533] pb-3">
            <BrainCircuit className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            <span>Demonstrated Topic Competency & Mastery Profile</span>
          </h2>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Strengths */}
            <div className="p-4 rounded-xl bg-emerald-50/80 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/30 space-y-2">
              <span className="text-xs font-bold text-emerald-800 dark:text-emerald-300 uppercase tracking-wider flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                <span>Demonstrated Strengths (Mastery &ge; 75%)</span>
              </span>
              {knowledgeState.summary.demonstrated_strengths?.length > 0 ? (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {knowledgeState.summary.demonstrated_strengths.map((str, idx) => (
                    <Badge key={idx} variant="emerald" size="sm">
                      {str}
                    </Badge>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  No topics met the &ge; 75% threshold in this session.
                </p>
              )}
            </div>

            {/* Weaknesses */}
            <div className="p-4 rounded-xl bg-rose-50/80 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 space-y-2">
              <span className="text-xs font-bold text-rose-800 dark:text-rose-300 uppercase tracking-wider flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 text-rose-500" />
                <span>Demonstrated Weaknesses (Mastery &lt; 50%)</span>
              </span>
              {knowledgeState.summary.demonstrated_weaknesses?.length > 0 ? (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {knowledgeState.summary.demonstrated_weaknesses.map((wk, idx) => (
                    <Badge key={idx} variant="rose" size="sm">
                      {wk}
                    </Badge>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  No weak topics fell below 50% threshold.
                </p>
              )}
            </div>
          </div>
        </Card>
      )}

      {/* Question-by-Question Evaluation Review */}
      {answers.length > 0 && (
        <Card className="p-6 space-y-4">
          <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2 border-b border-slate-100 dark:border-[#1E2533] pb-3">
            <FileText className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            <span>Turn-by-Turn Question & Evaluation Breakdown ({answers.length})</span>
          </h2>

          <div className="space-y-3">
            {answers.map((ans, idx) => {
              const isExpanded = !!expandedAnswers[idx];
              const score =
                ans.overall_score !== null && ans.overall_score !== undefined
                  ? Math.round(ans.overall_score)
                  : null;
              const feedback = ans.feedback || {};

              return (
                <div
                  key={ans.answer_id || idx}
                  className="rounded-xl border border-slate-200/80 dark:border-[#202636] bg-slate-50/50 dark:bg-[#11141C] overflow-hidden transition-all shadow-2xs"
                >
                  <div
                    onClick={() => toggleAnswerExpand(idx)}
                    className="p-4 cursor-pointer hover:bg-slate-100/60 dark:hover:bg-[#161B26] flex items-center justify-between gap-3 transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      <div className="w-7 h-7 rounded-lg bg-indigo-50 dark:bg-indigo-500/15 border border-indigo-200 dark:border-indigo-500/30 text-indigo-600 dark:text-indigo-400 flex items-center justify-center font-bold text-xs flex-shrink-0 font-mono">
                        Q{ans.slot_position || idx + 1}
                      </div>
                      <div className="text-xs">
                        <span className="font-bold text-slate-900 dark:text-slate-100">
                          {ans.candidate_answer
                            ? `${ans.candidate_answer.slice(0, 80)}...`
                            : 'Answer submission'}
                        </span>
                        <div className="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                          <span>
                            Status:{' '}
                            <span className="text-slate-800 dark:text-slate-200 font-semibold">
                              {ans.status}
                            </span>
                          </span>
                          {ans.attempt_number > 1 && (
                            <span>• Attempt #{ans.attempt_number}</span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-3">
                      {score !== null && (
                        <span className="px-2.5 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-500/15 border border-indigo-200 dark:border-indigo-500/30 text-indigo-700 dark:text-indigo-300 font-bold text-xs font-mono">
                          {score}/100
                        </span>
                      )}
                      {isExpanded ? (
                        <ChevronUp className="w-4 h-4 text-slate-400" />
                      ) : (
                        <ChevronDown className="w-4 h-4 text-slate-400" />
                      )}
                    </div>
                  </div>

                  {isExpanded && (
                    <div className="p-4 border-t border-slate-200/80 dark:border-[#202636] bg-white dark:bg-[#0E1118] space-y-4 text-xs animate-fadeIn">
                      {/* Failure Reason */}
                      {ans.status === 'FAILED' && ans.error_message && (
                        <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 text-rose-800 dark:text-rose-200 text-[11px]">
                          <strong>Evaluation error:</strong> {ans.error_message}
                        </div>
                      )}

                      {/* Full Answer Text */}
                      {ans.candidate_answer && (
                        <div className="space-y-1">
                          <span className="text-[11px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider block">
                            Submitted Candidate Answer
                          </span>
                          <div className="p-3 bg-slate-50 dark:bg-[#11141C] rounded-xl border border-slate-200/80 dark:border-[#202636] text-slate-800 dark:text-slate-200 whitespace-pre-wrap font-mono text-[11px] leading-relaxed shadow-inner">
                            {ans.candidate_answer}
                          </div>
                        </div>
                      )}

                      {/* Evaluator Summary */}
                      {feedback.summary && (
                        <div className="space-y-1">
                          <span className="text-[11px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider block">
                            Evaluator Feedback Synthesis
                          </span>
                          <p className="text-slate-800 dark:text-slate-200 leading-relaxed bg-slate-50 dark:bg-[#11141C] p-3 rounded-xl border border-slate-200/80 dark:border-[#202636]">
                            {feedback.summary}
                          </p>
                        </div>
                      )}

                      {/* Strengths & Weaknesses */}
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
                        {feedback.strengths?.length > 0 && (
                          <div className="space-y-1.5 p-3 rounded-xl bg-emerald-50/80 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/30">
                            <span className="text-[11px] font-bold text-emerald-800 dark:text-emerald-300 uppercase tracking-wider">
                              Demonstrated Strengths
                            </span>
                            <ul className="list-disc list-inside space-y-1 text-emerald-900 dark:text-emerald-200 text-[11px]">
                              {feedback.strengths.map((str, sIdx) => (
                                <li key={sIdx}>{str}</li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {feedback.weaknesses?.length > 0 && (
                          <div className="space-y-1.5 p-3 rounded-xl bg-amber-50/80 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/30">
                            <span className="text-[11px] font-bold text-amber-800 dark:text-amber-300 uppercase tracking-wider">
                              Identified Weaknesses & Gaps
                            </span>
                            <ul className="list-disc list-inside space-y-1 text-amber-900 dark:text-amber-200 text-[11px]">
                              {feedback.weaknesses.map((wk, wIdx) => (
                                <li key={wIdx}>{wk}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>

                      {/* Missing Concepts */}
                      {feedback.missing_concepts?.length > 0 && (
                        <div className="space-y-1.5">
                          <span className="text-[11px] font-bold text-indigo-700 dark:text-indigo-400 uppercase tracking-wider">
                            Expected Concepts Omitted
                          </span>
                          <div className="flex flex-wrap gap-1.5">
                            {feedback.missing_concepts.map((concept, cIdx) => (
                              <Badge key={cIdx} variant="indigo" size="sm">
                                {concept}
                              </Badge>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {/* Personalised Learning Saga Link */}
      {learningSummary && (
        <div className="rounded-2xl bg-gradient-to-r from-indigo-50 via-pink-50 to-amber-50 dark:from-indigo-950/60 dark:via-purple-950/60 dark:to-amber-950/40 border border-pink-200 dark:border-indigo-700/60 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="space-y-1">
            <p className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
              <Compass className="w-4 h-4 text-rose-500" />
              Personalised Learning Saga Map Ready
            </p>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              {learningSummary.weaknesses_count} focus areas allocated into {learningSummary.queue_total} daily quest days
              {learningSummary.newly_unlocked_badges?.length > 0
                ? ` · Unlocked ${learningSummary.newly_unlocked_badges.map((b) => b.badge_name).join(', ')}!`
                : '.'}
            </p>
          </div>
          <Link
            to="/learning"
            className="inline-flex items-center justify-center px-4 py-2 rounded-xl bg-gradient-to-r from-rose-500 to-pink-600 text-white text-xs font-bold shadow-sm hover:brightness-105 whitespace-nowrap"
          >
            Open Learning Map
          </Link>
        </div>
      )}

      {/* Navigation Actions */}
      <div className="flex flex-col sm:flex-row items-center justify-between gap-4 pt-4 border-t border-slate-200/80 dark:border-[#1E2535]">
        <Button
          variant="outline"
          size="md"
          iconLeft={LayoutDashboard}
          onClick={() => (window.location.href = '/dashboard')}
        >
          Return to Dashboard
        </Button>

        <Button
          variant="primary"
          size="md"
          iconLeft={RotateCw}
          onClick={onRestart || (() => (window.location.href = '/interview'))}
        >
          Practice Another Interview
        </Button>
      </div>
    </div>
  );
}
