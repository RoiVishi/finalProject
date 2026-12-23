import { ForbiddenException } from '@nestjs/common';
import { projectCardNumbers } from '../projects/project-card';
import { ProjectRole } from '../projects/project-member.entity';
import { PREDICTION_FIELDS } from './prediction-scope';
import { rankingSource } from './ranking-source';
import { TaskStatus } from './task.entity';
import { TasksService } from './tasks.service';

/** PRED-23 (KAN-139): while the rule is shown, nothing of the model leaves the server. */
describe('PRED-23 — RANKING_SOURCE=rule', () => {
  const SUB = { userId: 'u-sub', role: ProjectRole.SUBCONTRACTOR };
  const PM = { userId: 'u-pm', role: ProjectRole.PROJECT_MANAGER };
  const V6 = {
    lateProbability: 0.82, riskLevel: 'high', reliability: 'within_project_history', predictionBasis: 'x',
    modelVersion: 'v6', predictedAt: new Date('2026-12-01T08:00:00Z'),
    lastPredictionAttemptAt: new Date('2026-12-01T08:00:00Z'), lastPredictionOutcome: 'stored',
  };
  const before = process.env.RANKING_SOURCE;
  let ai: { predictProject: jest.Mock; explainProject: jest.Mock };
  let service: TasksService;

  const build = (source?: string) => {
    if (source === undefined) delete process.env.RANKING_SOURCE;
    else process.env.RANKING_SOURCE = source;
    const project = { id: 'p1', layout: null };
    const A = { id: 'A', name: 'שלד', status: TaskStatus.IN_PROGRESS, plannedStart: '2026-01-01', project,
      assignee: { id: 'u-other' }, predecessors: [], ...V6 };
    const B = { id: 'B', name: 'חשמל', status: TaskStatus.PLANNED, plannedStart: '2026-02-01', project,
      assignee: { id: 'u-sub' }, predecessors: [A], ...V6 };
    const C = { id: 'C', name: 'צנרת', status: TaskStatus.PLANNED, plannedStart: '2026-02-01', project,
      assignee: null, predecessors: [A], ...V6 };
    const rows = [A, B, C];
    ai = { predictProject: jest.fn(async () => null), explainProject: jest.fn(async () => null) }; // the AI service is down
    service = new TasksService(
      {
        find: jest.fn(async () => rows),
        findOne: jest.fn(async ({ where }: { where: { id: string } }) => rows.find((r) => r.id === where.id) ?? null),
        save: jest.fn(async (x: unknown) => x), update: jest.fn(),
      } as never,
      { findOne: jest.fn(async () => project) } as never,
      ai as never,
      { findActiveMembership: jest.fn() } as never,
      { record: jest.fn() } as never,
      { taskAssigned: jest.fn() } as never,
    );
  };

  beforeEach(() => build('rule'));
  afterEach(() => service.onModuleDestroy());
  afterAll(() => {
    if (before === undefined) delete process.env.RANKING_SOURCE;
    else process.env.RANKING_SOURCE = before;
  });

  /** No prediction field and no v6 value anywhere in an answer, at any depth. */
  const expectNoModel = (answer: unknown) => {
    const json = JSON.stringify(answer);
    // a null under a known key says "no prediction"; a value would be the model's
    for (const f of PREDICTION_FIELDS) expect(json).not.toMatch(new RegExp(`"${f}":(?!null)`));
    expect(json).not.toContain('0.82');
    expect(json).not.toContain('v6');
  };

  it('GET /tasks carries the ranking, and works with the AI service down', async () => {
    const list = await service.findByProject('p1', PM) as Record<string, unknown>[];
    expectNoModel(list);
    expect(list.map((x) => x.rankingSource)).toEqual(['rule', 'rule', 'rule']);
    expect(list[0].workRank).toEqual({ successors: 2, rank: 1, of: 3, mark: 'top', tieBrokenBy: null });
    expect(list[1]).toMatchObject({ blocked: true, workRank: { successors: 0, mark: null } });
    expect(ai.predictProject).not.toHaveBeenCalled();
  });

  it('GET /tasks/:id gives the same place as the list', async () => {
    const one = await service.findOne('A', PM) as Record<string, unknown>;
    expectNoModel(one);
    expect(one.workRank).toMatchObject({ successors: 2, rank: 1, of: 3 });
  });

  it('a subcontractor gets the ranking of their own activity only (AUTH-2)', async () => {
    const list = await service.findByProject('p1', SUB) as Record<string, unknown>[];
    expectNoModel(list);
    expect(list.filter((x) => 'workRank' in x).map((x) => x.id)).toEqual(['B']);
    expect(await service.findOne('A', SUB)).not.toHaveProperty('workRank');
    await expect(service.explain('A', SUB)).rejects.toBeInstanceOf(ForbiddenException);
  });

  it('the explanation is the rule itself: no SHAP and no AI call', async () => {
    const e = await service.explain('A', PM);
    expect(e).toMatchObject({ status: 'rule', workRank: { successors: 2 }, prediction: null, contributions: [] });
    expect(ai.explainProject).not.toHaveBeenCalled();
  });

  it('the prediction routes answer without a number', async () => {
    const answers = [
      await service.projectPredictions('p1', PM),
      await service.refreshProjectPredictionsFor('p1', PM),
      await service.refreshPrediction('A', PM.role, PM.userId),
    ];
    answers.forEach(expectNoModel);
    expect(answers[0]).toMatchObject({ predictions: [], rankingSource: 'rule' });
    expect(answers[2]).toMatchObject({ prediction: null, rankingSource: 'rule' });
    expect(ai.predictProject).not.toHaveBeenCalled();
  });

  it('the answer to an edit carries no number either', async () => {
    expectNoModel(await service.update('A', { name: 'שלד קומה 1' } as never, PM));
    expectNoModel(await service.changeStatus('A', TaskStatus.COMPLETED, PM));
    expectNoModel(await service.removeDependency('B', 'A', PM));
    expectNoModel(await service.addDependency('B', 'C', PM));
  });

  it('the home card has no risk index', () => {
    const tasks = [{ status: TaskStatus.PLANNED, predecessors: [], lateProbability: 0.82, predictedAt: new Date() }];
    expect(projectCardNumbers(tasks, PM, 'rule')).toEqual({ blockedCount: 0 });
  });

  it('without the setting everything stays as it was', async () => {
    build(undefined);
    const list = await service.findByProject('p1', PM) as Record<string, unknown>[];
    expect(list[0]).toMatchObject({ lateProbability: 0.82, riskLevel: 'high' });
    expect(list[0]).not.toHaveProperty('workRank');
    expect(list[0]).not.toHaveProperty('rankingSource');
  });

  it('refuses an unknown value instead of falling back to the model', () => {
    expect(() => rankingSource('rules')).toThrow('RANKING_SOURCE');
    expect(rankingSource('')).toBe('model');
  });
});
