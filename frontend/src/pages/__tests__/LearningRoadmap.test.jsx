import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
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
  submitLearningTask: vi.fn(),
  refillBrokenStreak: vi.fn(),
  updateLearningPreferences: vi.fn(),
}));

import {
  getLearningHistory,
  getLearningPeers,
  getLearningPlan,
  getTodayLearningTask,
  refillBrokenStreak,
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
    concept_brief: `Short brief on ${skillName}.`,
    prompt_text: `How does ${skillName} work reliably?`,
    expected_key_points: ['key mechanism', 'edge case'],
    status,
    attempts_count: 0,
    last_attempt_score: score,
    completed_at: status === 'COMPLETED' ? '2026-12-21T10:00:00Z' : null,
  };
}

describe('LearningRoadmap - Strictly Real Data + Locked Until Allocated', () => {
  beforeEach(() => {
    vi.clearAllMocks();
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
      max_nodes: 20,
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
    expect(screen.queryByText(/Arrays & Hashing Valley/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Trees & Graph Peaks/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/System Design Citadel/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Day 1 · Locked/i)).not.toBeInTheDocument();
    expect(screen.getByTestId('saga-node-1')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_UNALLOCATED'));
    expect(screen.getByTestId('saga-node-8')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_UNALLOCATED'));
    expect(screen.getByRole('link', { name: /Start Mock Interview/i })).toHaveAttribute('href', '/interview');
  });

  it('renders allocated tasks, completed stars, HK avatar, Chunky Modal & streak refill', async () => {
    const doneTask = makeTask('t-done', 1, 'Indexing', 'COMPLETED', 90);
    const activeTask = makeTask('t-curr', 2, 'Caching', 'ACTIVE', null);
    const futureTask = makeTask('t-fut', 3, 'Concurrency', 'PENDING', null);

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
      max_nodes: 20,
      current_user_day: 2,
      peers: [
        {
          label: 'Learner 1',
          initials: 'L1',
          color: '#ec4899',
          day_node: 5,
          is_milestone_node: true,
          best_score: 88,
        },
      ],
      leaderboard_by_day: {
        2: [{ label: 'Learner 1', initials: 'L1', color: '#ec4899', day_node: 5, best_score: 88 }],
      },
    });

    render(<LearningRoadmap />);

    await waitFor(() => {
      expect(screen.getByTestId('saga-node-2')).toHaveAttribute('aria-label', expect.stringContaining('CURRENT'));
    });

    expect(screen.getByTestId('hud-exp')).toHaveTextContent('75 XP');
    expect(screen.getByText('1/3 Cleared')).toBeInTheDocument();
    expect(screen.getByLabelText('Player HK')).toBeInTheDocument();
    expect(screen.getByTestId('node-stars-1')).toBeInTheDocument();
    expect(screen.getByTestId('saga-node-3')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_ALLOCATED'));
    expect(screen.getByTestId('saga-node-20')).toHaveAttribute('aria-label', expect.stringContaining('LOCKED_UNALLOCATED'));

    fireEvent.click(screen.getByTestId('saga-node-3'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId('saga-node-2'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /START SESSION/i }));
    const textarea = screen.getByPlaceholderText(/Write a clear explanation/i);
    fireEvent.change(textarea, {
      target: { value: 'Caching keeps hot items in memory with LRU eviction edge case safety.' },
    });

    submitLearningTask.mockResolvedValueOnce({
      task_id: activeTask.id,
      attempt_id: 'att-1',
      score: 86,
      passed: true,
      task_status: 'COMPLETED',
      feedback: 'Clear explanation covering the key idea.',
      missing_points: [],
      idempotent_replay: false,
      exp_awarded: 25,
      current_streak: 1,
      longest_streak: 4,
      exp_balance: 100,
      unlocked_badges: [],
    });

    fireEvent.click(screen.getByRole('button', { name: /SUBMIT ANSWER/i }));

    await waitFor(() => {
      expect(screen.getByTestId('modal-win-state')).toBeInTheDocument();
    });

    refillBrokenStreak.mockResolvedValueOnce({
      streak_summary: { exp_balance: 50, current_streak: 5, recoverable_streak: 0 },
      exp_spent: 50,
      notice: 'Refilled 4-day streak using 50 EXP.',
    });
    fireEvent.click(screen.getByRole('button', { name: /NEXT LEVEL/i }));
    fireEvent.click(screen.getByTestId('banner-refill-streak'));

    await waitFor(() => {
      expect(refillBrokenStreak).toHaveBeenCalledTimes(1);
    });
  });
});
