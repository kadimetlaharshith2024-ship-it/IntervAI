import React, { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  X,
  CheckCircle,
  XCircle,
  Star,
  Zap,
  Target,
  BookOpen,
  Lightbulb,
  Clock,
  ArrowRight,
  ChevronRight,
  RotateCcw,
  AlertCircle,
  Sparkles,
} from 'lucide-react';
import {
  startLearningTaskLesson,
  generateLearningTaskQuestions,
  submitLearningTask,
  retryLearningTask,
} from '../../api/learning';
import './ChunkyLevelModal.css';

function formatTimer(totalSeconds) {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

const DEFAULT_TIERS = ['easy', 'medium', 'hard'];

const ChunkyLevelModal = ({ task, onClose, onComplete, onExpUpdated, streakSummary }) => {
  const [activeTask, setActiveTask] = useState(task);
  const [phase, setPhase] = useState('intro'); // intro, playing, result
  const [currentQuestion, setCurrentQuestion] = useState(0);
  const [answers, setAnswers] = useState({});
  const [checkedQuestions, setCheckedQuestions] = useState({});
  const [result, setResult] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isRetrying, setIsRetrying] = useState(false);
  const [loadingLesson, setLoadingLesson] = useState(false);
  const [generatingQuestions, setGeneratingQuestions] = useState(false);
  const [errorMsg, setErrorMsg] = useState(null);

  const initialTimer = task?.status === 'COMPLETED' ? 0 : (task?.reading_timer_seconds ?? 90);
  const [secondsLeft, setSecondsLeft] = useState(initialTimer);

  const modalRef = useRef(null);
  const idempotencyKeyRef = useRef(`task-${task?.id}-${Date.now()}`);
  const sessionStartedForIdRef = useRef(null);

  useEffect(() => {
    setActiveTask(task);
    setPhase('intro');
    setCurrentQuestion(0);
    setAnswers({});
    setCheckedQuestions({});
    setResult(null);
    setErrorMsg(null);
    setSecondsLeft(task?.status === 'COMPLETED' ? 0 : (task?.reading_timer_seconds ?? 90));
    idempotencyKeyRef.current = `task-${task?.id}-${Date.now()}`;
    sessionStartedForIdRef.current = null;
  }, [task?.id]);

  // Step 1 & 2: Ensure Gemini lesson paragraphs first, then generate 3 MCQs during the 90s study session
  useEffect(() => {
    if (!task?.id || sessionStartedForIdRef.current === task.id) return;
    sessionStartedForIdRef.current = task.id;

    let cancelled = false;
    const runStudyPipeline = async () => {
      let current = task;
      if (current.source !== 'gemini' && current.source !== 'gemini_lesson') {
        setLoadingLesson(true);
        setErrorMsg(null);
        try {
          const updatedLesson = await startLearningTaskLesson(current.id);
          if (!cancelled && updatedLesson) {
            current = updatedLesson;
            setActiveTask(updatedLesson);
          }
        } catch (err) {
          if (!cancelled) {
            setErrorMsg(err.message || 'Could not generate Gemini lesson. Using saved refresher.');
          }
        } finally {
          if (!cancelled) {
            setLoadingLesson(false);
          }
        }
      }

      if (cancelled) return;

      if (current.source !== 'gemini' || (current.mcq_questions || []).length !== 3) {
        setGeneratingQuestions(true);
        try {
          const updatedWithMcqs = await generateLearningTaskQuestions(current.id);
          if (!cancelled && updatedWithMcqs) {
            setActiveTask(updatedWithMcqs);
          }
        } catch (err) {
          if (!cancelled) {
            setErrorMsg(err.message || 'Could not generate Gemini questions. Using fallback questions.');
          }
        } finally {
          if (!cancelled) {
            setGeneratingQuestions(false);
          }
        }
      }
    };
    runStudyPipeline();

    return () => {
      cancelled = true;
    };
  }, [task?.id]);

  // Step 3: 90-second reading timer countdown during intro phase (single interval, no per-second teardown)
  useEffect(() => {
    if (phase !== 'intro' || loadingLesson) return undefined;
    const timerId = setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          clearInterval(timerId);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timerId);
  }, [phase, loadingLesson]);

  const mcqs = activeTask?.mcq_questions || [];
  const totalQuestions = mcqs.length;
  const retryCostExp = result?.retry_cost_exp ?? activeTask?.retry_cost_exp ?? 40;
  const currentExpBalance = result?.exp_balance ?? streakSummary?.exp_balance ?? 0;

  const handleAnswerSelect = (questionIndex, optionIndex) => {
    if (checkedQuestions[questionIndex]) return; // Lock option once checked
    setAnswers((prev) => ({
      ...prev,
      [questionIndex]: optionIndex,
    }));
  };

  const handleStartSession = () => {
    if (secondsLeft > 0 || generatingQuestions || totalQuestions === 0) return;
    setErrorMsg(null);
    setPhase('playing');
    setCurrentQuestion(0);
  };

  const handleCheckOrAdvance = async () => {
    const isChecked = Boolean(checkedQuestions[currentQuestion]);

    // First click: reveal immediately whether picked option is right or wrong, then transform button to Next/Submit
    if (!isChecked) {
      if (answers[currentQuestion] === undefined) return;
      setCheckedQuestions((prev) => ({ ...prev, [currentQuestion]: true }));
      return;
    }

    // Second click (button has transformed into Next or Submit & Evaluate)
    if (currentQuestion < totalQuestions - 1) {
      setCurrentQuestion((prev) => prev + 1);
      return;
    }

    await handleSubmit();
  };

  const handlePrevQuestion = () => {
    if (currentQuestion > 0) {
      setCurrentQuestion((prev) => prev - 1);
    }
  };

  const handleSubmit = async () => {
    if (Object.keys(answers).length < totalQuestions || totalQuestions === 0) {
      setErrorMsg('Please answer all 3 questions before submitting.');
      return;
    }

    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      const mcqAnswers = Object.entries(answers).map(([qIdx, optIdx]) => ({
        question_index: parseInt(qIdx, 10),
        selected_option: optIdx,
      }));

      const data = await submitLearningTask(activeTask.id, {
        userResponse: 'MCQ task completion',
        mcqAnswers,
        idempotencyKey: idempotencyKeyRef.current,
      });

      setResult(data);
      setPhase('result');
      onExpUpdated?.();
    } catch (error) {
      setErrorMsg(error?.message || 'Failed to submit answers. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRetryWithExp = async () => {
    if (isRetrying) return;
    setIsRetrying(true);
    setErrorMsg(null);
    try {
      const retryData = await retryLearningTask(activeTask.id);
      if (retryData?.task) {
        setActiveTask(retryData.task);
      }
      idempotencyKeyRef.current = `task-${activeTask.id}-${Date.now()}`;
      setAnswers({});
      setCheckedQuestions({});
      setResult(null);
      setCurrentQuestion(0);
      setPhase('playing');
      onExpUpdated?.();
    } catch (err) {
      setErrorMsg(err?.message || 'Unable to retry task.');
    } finally {
      setIsRetrying(false);
    }
  };

  const handleContinue = () => {
    onComplete?.(result);
    onClose();
  };

  const getCorrectCount = () => {
    if (result?.correct_count !== undefined) return result.correct_count;
    if (!result?.mcq_results) return 0;
    return result.mcq_results.filter((r) => r.is_correct).length;
  };

  const getStars = () => {
    if (result?.stars_earned !== undefined) {
      return result.stars_earned;
    }
    const correct = getCorrectCount();
    if (correct === totalQuestions && totalQuestions > 0) return 3;
    if (correct >= 2) return 2;
    if (correct >= 1) return 1;
    return 0;
  };

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && phase !== 'result') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [phase, onClose]);

  if (!activeTask) return null;

  const progress =
    phase === 'result'
      ? 100
      : phase === 'intro'
      ? 15
      : totalQuestions > 0
      ? ((currentQuestion + 1) / totalQuestions) * 100
      : 100;

  const currentMcq = mcqs[currentQuestion];
  const currentTier = (currentMcq?.difficulty_tier || DEFAULT_TIERS[currentQuestion] || 'medium').toLowerCase();
  const isCurrentChecked = Boolean(checkedQuestions[currentQuestion]);
  const selectedOpt = answers[currentQuestion];
  const correctOpt = currentMcq?.correct_index;
  const isLastQuestion = currentQuestion === totalQuestions - 1;
  const canStartQuiz = !loadingLesson && !generatingQuestions && secondsLeft === 0 && totalQuestions > 0;
  const canAffordRetry = currentExpBalance >= retryCostExp;

  return createPortal(
    <div className="chunky-modal-overlay" onClick={onClose}>
      <motion.div
        ref={modalRef}
        className="chunky-modal"
        onClick={(e) => e.stopPropagation()}
        initial={{ opacity: 0, scale: 0.9, y: 20 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.9, y: 20 }}
        transition={{ type: 'spring', stiffness: 300, damping: 30 }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="modal-title"
      >
        {/* Header */}
        <div className="modal-header">
          <div className="modal-header-left">
            <div className="skill-badge">{activeTask.skill_name}</div>
            <h2 id="modal-title" className="modal-title">
              {activeTask.title}
            </h2>
          </div>
          <div className="modal-header-right">
            <div className="streak-mini">
              <Zap className="streak-icon" />
              <span>{streakSummary?.current_streak || 0} day streak</span>
            </div>
            <button className="close-btn" onClick={onClose} aria-label="Close">
              <X size={20} />
            </button>
          </div>
        </div>

        {/* Progress Bar */}
        <div className="progress-bar-container">
          <motion.div
            className="progress-bar-fill"
            style={{ width: `${progress}%` }}
            animate={{ width: `${progress}%` }}
            transition={{ type: 'spring', stiffness: 200, damping: 20 }}
          />
        </div>

        {errorMsg && (
          <div className="modal-error-banner" role="alert">
            <AlertCircle size={16} />
            <span>{errorMsg}</span>
          </div>
        )}

        <AnimatePresence mode="wait">
          {/* INTRO / 90s STUDY PHASE */}
          {phase === 'intro' && (
            <motion.div
              key="intro"
              className="modal-phase intro-phase"
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -20 }}
              transition={{ duration: 0.25 }}
            >
              <div className="intro-content">
                {/* 90-Second Study Timer & Gemini Generation Status */}
                <div className="study-timer-banner" data-testid="study-timer-banner">
                  <div className="study-timer-left">
                    <Clock className="study-timer-icon" />
                    <div>
                      <div className="study-timer-title">
                        {secondsLeft > 0 ? '90-Second Focused Study Session' : 'Study Session Complete'}
                      </div>
                      <div className="study-timer-subtitle">
                        {generatingQuestions
                          ? 'Gemini is crafting your 3 progressive questions (Easy → Medium → Hard)...'
                          : secondsLeft > 0
                          ? 'Read both paragraphs carefully. Questions unlock when the timer hits 00:00.'
                          : 'Your 3 Easy / Medium / Hard questions are unlocked and ready!'}
                      </div>
                    </div>
                  </div>
                  <div className={`study-timer-pill ${secondsLeft === 0 ? 'ready' : ''}`}>
                    {secondsLeft > 0 ? formatTimer(secondsLeft) : 'READY'}
                  </div>
                </div>

                {/* Teaching Content */}
                <div className="teaching-section">
                  <div className="teaching-header">
                    <BookOpen className="teaching-icon" />
                    <h3>Concept Refresher</h3>
                    {activeTask.source?.startsWith('gemini') && (
                      <span className="gemini-tag">
                        <Sparkles size={12} />
                        Gemini Lesson
                      </span>
                    )}
                  </div>
                  {loadingLesson ? (
                    <div className="lesson-loading">
                      <div className="spinner" />
                      <span>Preparing tailored explanation with Gemini...</span>
                    </div>
                  ) : (
                    <div className="teaching-paragraphs">
                      <p className="teaching-paragraph">{activeTask.teaching_paragraph_1}</p>
                      <p className="teaching-paragraph">{activeTask.teaching_paragraph_2}</p>
                    </div>
                  )}
                </div>

                {/* Start Questions Button (Locked until 90s completes + questions ready) */}
                <motion.button
                  className="start-btn"
                  onClick={handleStartSession}
                  disabled={!canStartQuiz}
                  whileHover={canStartQuiz ? { scale: 1.02 } : undefined}
                  whileTap={canStartQuiz ? { scale: 0.98 } : undefined}
                  data-testid="start-questions-btn"
                >
                  {loadingLesson ? (
                    <span>PREPARING LESSON...</span>
                  ) : generatingQuestions ? (
                    <span>GENERATING 3 QUESTIONS ({formatTimer(secondsLeft)})...</span>
                  ) : secondsLeft > 0 ? (
                    <span>UNLOCKS IN {formatTimer(secondsLeft)}</span>
                  ) : (
                    <>
                      <span>START 3 QUESTIONS (EASY → HARD)</span>
                      <ArrowRight size={18} />
                    </>
                  )}
                </motion.button>
              </div>
            </motion.div>
          )}

          {/* PLAYING PHASE */}
          {phase === 'playing' && currentMcq && (
            <motion.div
              key="playing"
              className="modal-phase playing-phase"
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -20 }}
              transition={{ duration: 0.25 }}
            >
              <div className="playing-content">
                {/* Question Counter */}
                <div className="question-counter">
                  <span>
                    Question {currentQuestion + 1} of {totalQuestions}
                  </span>
                  <div className="question-dots">
                    {Array.from({ length: totalQuestions }).map((_, i) => (
                      <span
                        key={i}
                        className={`question-dot ${i === currentQuestion ? 'active' : ''} ${
                          checkedQuestions[i] ? 'answered' : ''
                        }`}
                      />
                    ))}
                  </div>
                </div>

                {/* Question Card */}
                <AnimatePresence mode="wait">
                  <motion.div
                    key={currentQuestion}
                    className="question-card"
                    initial={{ opacity: 0, x: 25 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, x: -25 }}
                    transition={{ duration: 0.2 }}
                  >
                    <div className="question-header">
                      <Target className="question-icon" />
                      <span className="question-family">{activeTask.task_family.replace('_', ' ')}</span>
                      <span className={`difficulty-pill tier-${currentTier}`}>
                        {currentTier.toUpperCase()}
                      </span>
                    </div>
                    <h3 className="question-text">{currentMcq.question}</h3>

                    <div className="options-grid">
                      {currentMcq.options?.map((option, optIdx) => {
                        const isPicked = selectedOpt === optIdx;
                        const isCorrectOption = optIdx === correctOpt;
                        let optionStateClass = '';
                        if (isCurrentChecked) {
                          if (isCorrectOption) {
                            optionStateClass = 'correct-revealed';
                          } else if (isPicked && !isCorrectOption) {
                            optionStateClass = 'wrong-revealed';
                          }
                        } else if (isPicked) {
                          optionStateClass = 'selected';
                        }

                        return (
                          <button
                            key={optIdx}
                            type="button"
                            disabled={isCurrentChecked}
                            className={`option-btn ${optionStateClass}`}
                            onClick={() => handleAnswerSelect(currentQuestion, optIdx)}
                            data-testid={`mcq-option-${optIdx}`}
                          >
                            <span className="option-letter">{String.fromCharCode(65 + optIdx)}</span>
                            <span className="option-text">{option}</span>
                            {isCurrentChecked && isCorrectOption && (
                              <span className="option-check">
                                <CheckCircle size={20} />
                              </span>
                            )}
                            {isCurrentChecked && isPicked && !isCorrectOption && (
                              <span className="option-wrong">
                                <XCircle size={20} />
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>

                    {/* Immediate Feedback Right After Checking Answer */}
                    {isCurrentChecked && (
                      <motion.div
                        className={`immediate-feedback ${selectedOpt === correctOpt ? 'is-correct' : 'is-wrong'}`}
                        initial={{ opacity: 0, y: 8 }}
                        animate={{ opacity: 1, y: 0 }}
                        data-testid="immediate-mcq-feedback"
                      >
                        <div className="immediate-feedback-title">
                          {selectedOpt === correctOpt ? (
                            <>
                              <CheckCircle size={18} />
                              <span>Correct!</span>
                            </>
                          ) : (
                            <>
                              <XCircle size={18} />
                              <span>
                                Incorrect — Correct option is {String.fromCharCode(65 + (correctOpt ?? 0))}
                              </span>
                            </>
                          )}
                        </div>
                        {currentMcq.explanation && (
                          <p className="immediate-feedback-expl">{currentMcq.explanation}</p>
                        )}
                      </motion.div>
                    )}
                  </motion.div>
                </AnimatePresence>

                {/* Navigation: Same Button Transforms Check Answer -> Next Question / Submit & Evaluate */}
                <div className="navigation">
                  <button
                    type="button"
                    className="nav-btn prev"
                    onClick={handlePrevQuestion}
                    disabled={currentQuestion === 0}
                    aria-label="Previous question"
                  >
                    <ChevronRight className="nav-icon" style={{ transform: 'rotate(180deg)' }} />
                    Previous
                  </button>

                  <div className="nav-center">
                    <button
                      type="button"
                      className={`nav-btn ${isCurrentChecked ? 'submit' : 'next'}`}
                      onClick={handleCheckOrAdvance}
                      disabled={selectedOpt === undefined || isSubmitting}
                      data-testid="primary-question-btn"
                    >
                      {isSubmitting ? (
                        <>
                          <div className="spinner" />
                          Evaluating with Gemini...
                        </>
                      ) : !isCurrentChecked ? (
                        <>
                          Check Answer
                          <CheckCircle className="nav-icon" />
                        </>
                      ) : isLastQuestion ? (
                        <>
                          Submit & Evaluate
                          <ChevronRight className="nav-icon" />
                        </>
                      ) : (
                        <>
                          Next Question
                          <ChevronRight className="nav-icon" />
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </div>
            </motion.div>
          )}

          {/* RESULT PHASE */}
          {phase === 'result' && (
            <motion.div
              key="result"
              className="modal-phase result-phase"
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -20 }}
              transition={{ duration: 0.25 }}
            >
              <div className="result-content" data-testid="modal-win-state">
                {/* Stars Animation */}
                <div className="stars-container">
                  {Array.from({ length: 3 }).map((_, i) => (
                    <motion.div
                      key={i}
                      className={`star ${i < getStars() ? 'earned' : ''}`}
                      initial={{ scale: 0, rotate: -180 }}
                      animate={{ scale: 1, rotate: 0 }}
                      transition={{
                        type: 'spring',
                        stiffness: 200,
                        damping: 15,
                        delay: i * 0.12 + 0.1,
                      }}
                    >
                      <Star className="star-icon" size={48} />
                    </motion.div>
                  ))}
                </div>

                <h2 className="result-title">
                  {getCorrectCount() === totalQuestions ? 'Perfect Mastery!' : result?.passed ? 'Level Complete!' : 'Keep Practicing!'}
                </h2>

                <p className="result-feedback">{result?.feedback}</p>

                {/* Score Summary */}
                <div className="score-summary">
                  <div className="score-main">
                    <span className="score-value">{result?.score ?? 0}%</span>
                    <span className="score-label">Score</span>
                  </div>
                  <div className="score-details">
                    <div className="score-detail">
                      <span className="detail-value">
                        {getCorrectCount()}/{totalQuestions}
                      </span>
                      <span className="detail-label">Correct</span>
                    </div>
                    <div className="score-detail">
                      <span className="detail-value">+{result?.exp_awarded || 0}</span>
                      <span className="detail-label">EXP Earned</span>
                    </div>
                    <div className="score-detail">
                      <span className="detail-value">{result?.current_streak || 0}</span>
                      <span className="detail-label">Streak</span>
                    </div>
                  </div>
                </div>

                {/* Question Review */}
                <div className="review-section">
                  <h3 className="review-title">
                    <BookOpen className="review-icon" />
                    Review Your Answers
                  </h3>
                  <div className="review-list">
                    {result?.mcq_results?.map((r, i) => (
                      <div key={i} className={`review-item ${r.is_correct ? 'correct' : 'incorrect'}`}>
                        <div className="review-question">
                          <span className="review-qnum">
                            Q{i + 1} • {(r.difficulty_tier || DEFAULT_TIERS[i] || 'medium').toUpperCase()}
                          </span>
                          <span className="review-qtext">{r.question}</span>
                        </div>
                        <div className="review-answers">
                          <div className={`review-answer ${r.is_correct ? 'user-correct' : 'user-incorrect'}`}>
                            <span className="answer-label">Your answer:</span>
                            <span className="answer-text">{r.user_answer}</span>
                            {r.is_correct ? (
                              <CheckCircle className="answer-check" />
                            ) : (
                              <XCircle className="answer-x" />
                            )}
                          </div>
                          {!r.is_correct && (
                            <div className="review-answer correct-answer">
                              <span className="answer-label">Correct:</span>
                              <span className="answer-text">{r.correct_answer}</span>
                              <CheckCircle className="answer-check" />
                            </div>
                          )}
                        </div>
                        <div className="review-explanation">
                          <Lightbulb className="explanation-icon" />
                          <span>{r.explanation}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Action Buttons (Retry deducts heavy EXP while keeping same questions) */}
                <div className="result-actions">
                  {getCorrectCount() < totalQuestions && (
                    <button
                      type="button"
                      className="action-btn retry"
                      onClick={handleRetryWithExp}
                      disabled={!canAffordRetry || isRetrying}
                      title={
                        canAffordRetry
                          ? `Retry the same 3 questions by spending ${retryCostExp} EXP`
                          : `Need ${retryCostExp} EXP to retry (balance: ${currentExpBalance} EXP)`
                      }
                      data-testid="retry-exp-btn"
                    >
                      <RotateCcw className="btn-icon" />
                      {isRetrying
                        ? 'Deducting EXP...'
                        : canAffordRetry
                        ? `Retry Same Questions (-${retryCostExp} EXP)`
                        : `Retry Locked (Need ${retryCostExp} EXP)`}
                    </button>
                  )}
                  <button type="button" className="action-btn continue" onClick={handleContinue}>
                    {result?.passed ? 'Next Level' : 'Continue'}
                    <ChevronRight className="btn-icon" />
                  </button>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>
    </div>,
    document.body
  );
};

export default ChunkyLevelModal;
