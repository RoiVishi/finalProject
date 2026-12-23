import { ProjectRole } from './project-member.entity';
import { ProjectsService } from './projects.service';
import { PREDICTION_FIELDS } from '../tasks/prediction-scope';

/**
 * AUTH-2 / KAN-128: GET /projects/:id embeds the project's activities and is open
 * to every member. It must not be a way around the scoping of GET /tasks.
 */
describe('GET /projects/:id — no prediction on the embedded activities', () => {
  const task = {
    id: 't1', name: 'חשמל', zone: 'floor-1/zone-1',
    lateProbability: 0.82, riskLevel: 'high', modelVersion: 'v6', reliability: 'within_project_history',
    predictedAt: new Date('2026-12-01T08:00:00Z'), lastPredictionOutcome: 'stored',
  };
  const project = { id: 'p1', name: 'מגדל', layout: null, tasks: [task] };
  const service = new ProjectsService(
    { findOne: jest.fn(async () => project) } as never,
    {} as never,
    { findActiveMembership: jest.fn(async () => ({ role: ProjectRole.SUBCONTRACTOR })) } as never,
    {} as never,
  );

  it('keeps the activity and removes every prediction field', async () => {
    const res = await service.findOne('p1', 'u-sub');
    expect(res.tasks[0]).toEqual({ id: 't1', name: 'חשמל', zone: 'floor-1/zone-1' });
    for (const f of PREDICTION_FIELDS) expect(res.tasks[0]).not.toHaveProperty(f);
  });

  it('does not mutate the entity', async () => {
    await service.findOne('p1', 'u-sub');
    expect(task.lateProbability).toBe(0.82);
  });
});
