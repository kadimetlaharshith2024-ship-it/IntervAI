import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import LearningRoadmap from '../LearningRoadmap';

vi.mock('react-router-dom', () => ({
  Link: ({ children, to, ...props }) => (
    <a href={to} {...props}>
      {children}
    </a>
  ),
}));

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ user: { full_name: 'Harshith Kadimetla', email: 'hk@example.com' } }),
}));

vi.mock('../../api/learning', () => ({
  getTodayLearningTask: vi.fn(),
  getLearningPlan: vi.fn(),
  getLearningHistory: vi.fn(),
  getLearningPeers: vi.fn(),
  startLearningTaskLesson: vi.fn(),
  generateLearningTaskQuestions: vi.fn(),
  submitLearningTask: vi.fn(),
  retryLearningTask: vi.fn(),
  refillBrokenStreak: vi.fn(),
  updateLearningPreferences: vi.fn(),
  getRewardsCatalog: vi.fn().mockResolvedValue({
    streak_summary: { exp_balance: 0, streak_points: 0, current_streak: 0, longest_streak: 0 },
    exp_to_sp_rate: 10,
    streak_points_per_day: 50,
    academic_year_note: 'Every Academic year the Rewards changes so WORK HARD TO CLAIM THEM',
    rewards: [],
    recent_transactions: [],
  }),
  convertExpToStreakPoints: vi.fn(),
  redeemReward: vi.fn(),
  isAbortError: () => false,
}));

import {
  generateLearningTaskQuestions,
  getLearningHistory,
  getLearningPeers,
  getLearningPlan,
  getTodayLearningTask,
  refillBrokenStreak,
  retryLearningTask,
  startLearningTaskLesson,
  submitLearningTask,
} from '../../api/learning';

function makeTask(id, pos, skillName, status = 'PENDING', score = null) {
  return {
    id,
    weakness_id: `wk-${pos}`,
    skill_id: pos,
    skill_name: skillName,
    queue_position: pos,
    step_index: 1,
    task_family: 'core_mechanism',
    subtopic_key: 'fundamentals',
    difficulty: 2,
    source: 'baseline',
    title: `${skillName} Mastery`,
    teaching_paragraph_1: `Paragraph 1 explaining ${skillName}.`,
    teaching_paragraph_2: `Paragraph 2 explaining edge cases in ${skillName}.`,
    mcq_questions: [
      {
        question: `Easy question on ${skillName}?`,
        options: ['Correct A', 'Wrong B', 'Wrong C', 'Wrong D'],
        correct_index: 0,
        difficulty_tier: 'easy',
        explanation: 'Correct A is right.',
      },
      {
        question: `Medium question on ${skillName}?`,
        options: ['Wrong A', 'Correct B', 'Wrong C', 'Wrong D'],
        correct_index: 1,
        difficulty_tier: 'medium',
        explanation: 'Correct B is right.',
      },
      {
        question: `Hard question on ${skillName}?`,
        options: ['Wrong A', 'Wrong B', 'Correct C', 'Wrong D'],
        correct_index: 2,
        difficulty_tier: 'hard',
        explanation: 'Correct C is right.',
      },
    ],
    expected_key_points: ['key mechanism', 'edge case'],
    status,
    attempts_count: 0,
    last_attempt_score: score,
    completed_at: status === 'COMPLETED' ? '2026-12-21T10:00:00Z' : null,
    reading_timer_seconds: 90,
    retry_cost_exp: 40,
  };
}

describe('LearningRoadmap - Strictly Real Data + 90s Timer + 3-Tier MCQs + EXP Retry', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows 0d streak, 0 XP, 0 stars, and all nodes locked when user has not attempted an interview', async () => {
    getTodayLearningTask.mockResolvedValue({
      has_task: false,
      task: null,
      completed_today: false,
      queue_remaining: 0,
      open_weaknesses_count: 0,
      protection_notice: null,
      streak_summary: {
        exp_balance: 0,
        current_streak: 0,
        longest_streak: 0,
        streak_cycle_id: 1,
        recoverable_streak: 0,
        user_timezone: 'Asia/Kolkata',
        auto_streak_protection: true,
      },
    });
    getLearningPlan.mockResolvedValue({
      active_or_next: null,
      pending_tasks: [],
      completed_recent: [],
      weaknesses: [],
    });
    getLearningHistory.mockResolvedValue({
      streak_summary: { exp_balance: 0, current_streak: 0, recoverable_streak: 0 },
      transactions: [],
      daily_activity: [],
      badges: [],
    });
    getLearningPeers.mockResolvedValue({
      max_nodes: 50,
      current_user_day: 1,
      peers: [],
      leaderboard_by_day: {},
    });

    render(<LearningRoadmap />);

    await waitFor(() => {
      expect(screen.getByTestId('empty-roadmap-banner')).toBeInTheDocument();
    });

    expect(screen.getByTestId('hud-streak')).toHaveTextContent('0d Streak');
    expect(screen.getByTestId('hud-exp')).toHaveTextContent('0 XP');
    expect(screen.getByText('0/0 Cleared')).toBeInTheDocument();
    expect(screen.queryByTestId('node-stars-1')).not.toBeInTheDocument();
    expect(screen.getByTestId('saga-node-1')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_UNALLOCATED'));
    expect(screen.getByRole('link', { name: /Start Mock Interview/i })).toHaveAttribute('href', '/interview');
  });

  it('enforces 90s reading timer, generates Gemini MCQs, reveals Check->Next immediately, submits, and supports EXP retry', async () => {
    const doneTask = makeTask('t-done', 1, 'Indexing', 'COMPLETED', 90);
    const activeTask = makeTask('t-curr', 2, 'Caching', 'ACTIVE', null);
    activeTask.reading_timer_seconds = 2; // Fast timer for unit test while verifying countdown lock
    const futureTask = makeTask('t-fut', 3, 'Concurrency', 'PENDING', null);

    const geminiTask = { ...activeTask, source: 'gemini' };
    startLearningTaskLesson.mockResolvedValue({ ...activeTask, source: 'gemini_lesson' });
    generateLearningTaskQuestions.mockResolvedValue(geminiTask);

    getTodayLearningTask.mockResolvedValue({
      has_task: true,
      task: activeTask,
      completed_today: false,
      queue_remaining: 2,
      open_weaknesses_count: 2,
      protection_notice: null,
      streak_summary: {
        exp_balance: 75,
        current_streak: 0,
        longest_streak: 4,
        streak_cycle_id: 2,
        recoverable_streak: 4,
        user_timezone: 'Asia/Kolkata',
        auto_streak_protection: true,
      },
    });
    getLearningPlan.mockResolvedValue({
      active_or_next: activeTask,
      pending_tasks: [activeTask, futureTask],
      completed_recent: [doneTask],
      weaknesses: [],
    });
    getLearningHistory.mockResolvedValue({
      streak_summary: { exp_balance: 75, current_streak: 0, recoverable_streak: 4 },
      transactions: [],
      daily_activity: [],
      badges: [],
    });
    getLearningPeers.mockResolvedValue({
      max_nodes: 50,
      current_user_day: 2,
      peers: [],
      leaderboard_by_day: {},
    });

    render(<LearningRoadmap />);

    await waitFor(() => {
      expect(screen.getByTestId('saga-node-2')).toHaveAttribute('aria-label', expect.stringContaining('CURRENT'));
    });

    fireEvent.click(screen.getByTestId('saga-node-2'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    await waitFor(() => {
      expect(startLearningTaskLesson).toHaveBeenCalledWith(activeTask.id);
      expect(generateLearningTaskQuestions).toHaveBeenCalledWith(activeTask.id);
    });

    // Locked until timer reaches 00:00
    const startBtn = screen.getByTestId('start-questions-btn');
    expect(startBtn).toBeDisabled();

    await waitFor(() => {
      expect(screen.getByTestId('start-questions-btn')).not.toBeDisabled();
    }, { timeout: 3500 });

    fireEvent.click(screen.getByTestId('start-questions-btn'));

    // Q1 (Easy): pick option 0 -> Check Answer -> reveals immediate feedback & transforms button to Next Question
    await waitFor(() => {
      expect(screen.getByText('EASY')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId('mcq-option-0'));
    expect(screen.getByTestId('primary-question-btn')).toHaveTextContent(/Check Answer/i);
    fireEvent.click(screen.getByTestId('primary-question-btn'));

    expect(screen.getByTestId('immediate-mcq-feedback')).toHaveTextContent(/Correct!/i);
    expect(screen.getByTestId('primary-question-btn')).toHaveTextContent(/Next Question/i);
    fireEvent.click(screen.getByTestId('primary-question-btn'));

    // Q2 (Medium): pick wrong option 0 -> Check Answer -> reveals Incorrect -> Next Question
    await waitFor(() => {
      expect(screen.getByText('MEDIUM')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId('mcq-option-0'));
    fireEvent.click(screen.getByTestId('primary-question-btn'));
    expect(screen.getByTestId('immediate-mcq-feedback')).toHaveTextContent(/Incorrect/i);
    fireEvent.click(screen.getByTestId('primary-question-btn'));

    // Q3 (Hard): pick option 2 -> Check Answer -> transforms to Submit & Evaluate
    await waitFor(() => {
      expect(screen.getByText('HARD')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId('mcq-option-2'));
    fireEvent.click(screen.getByTestId('primary-question-btn'));
    expect(screen.getByTestId('primary-question-btn')).toHaveTextContent(/Submit & Evaluate/i);

    submitLearningTask.mockResolvedValueOnce({
      task_id: activeTask.id,
      attempt_id: 'att-1',
      score: 66.7,
      passed: true,
      task_status: 'COMPLETED',
      feedback: 'Strong Easy and Hard answers; review Medium scenario.',
      missing_points: ['Medium scenario'],
      mcq_results: [],
      idempotent_replay: false,
      exp_awarded: 16,
      current_streak: 1,
      longest_streak: 4,
      exp_balance: 91,
      unlocked_badges: [],
      stars_earned: 2,
      correct_count: 2,
      retry_cost_exp: 40,
      can_retry: true,
    });

    fireEvent.click(screen.getByTestId('primary-question-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('modal-win-state')).toBeInTheDocument();
    });

    // Retry button deducts 40 EXP and keeps same questions
    retryLearningTask.mockResolvedValueOnce({
      task: geminiTask,
      exp_spent: 40,
      exp_balance: 51,
      notice: 'Deducted 40 EXP',
    });

    fireEvent.click(screen.getByTestId('retry-exp-btn'));

    await waitFor(() => {
      expect(retryLearningTask).toHaveBeenCalledWith(activeTask.id);
    });
    await waitFor(() => {
      expect(screen.getByText('EASY')).toBeInTheDocument();
    });
  });
});
