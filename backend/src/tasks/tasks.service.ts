import {
  BadRequestException, ConflictException, ForbiddenException, Injectable, Logger,
  NotFoundException, OnModuleDestroy, OnModuleInit, ServiceUnavailableException,
} from '@nestjs/common';
import { InjectRepository } from '@nestjs/typeorm';
import { IsNull, Repository } from 'typeorm';
import {
  PredictionsService,
  ProjectGraphPayload,
  ProjectPrediction,
} from '../predictions/predictions.service';
import {
  canSeePrediction, scopeTaskForViewer, TaskViewer, withoutPrediction,
} from './prediction-scope';
import { PredictionFreshness, predictionFreshness } from './prediction-freshness';
import { predictionScope } from '../auth/permissions';
import { ActivityLogService } from '../common/activity-log.service';
import { NotificationsService } from '../common/notifications.service';
import { zoneExists } from '../projects/layout';
import { ProjectRole } from '../projects/project-member.entity';
import { ProjectMembersService } from '../projects/project-members.service';
import { Project } from '../projects/project.entity';
import { Blocker, BlockingState, blockingState } from './blocking';
import { buildWaitsFor, cyclePathFor, describePath } from './dependency-graph';
import { CreateTaskDto, UpdateTaskDto } from './dto/task.dto';
import { assertTransition, STATUS_LABELS } from './task-lifecycle';
import { rankingSource } from './ranking-source';
import { Task, TaskStatus } from './task.entity';
import { rankByDependentWork, WorkRank } from './work-ranking';

/** The identity of whoever is acting, as the guard already resolved it. */
export interface TaskActor {
  userId: string;
  role: ProjectRole;
}

/**
 * KAN-26 timing. Edits arrive in bursts (a planner drags five dates in a row),
 * so a change schedules ONE project recompute a few seconds later instead of
 * one per edit. The periodic pass catches what no edit announces - the
 * calendar itself moving the activities' position in the project timeline.
 * PREDICTION_REFRESH_DELAY_MS=-1 or PREDICTION_REFRESH_INTERVAL_HOURS=0
 * switches the respective trigger off.
 */
const envNumber = (name: string, fallback: number) => {
  const v = Number(process.env[name]);
  return process.env[name] !== undefined && Number.isFinite(v) ? v : fallback;
};

/** How many signed contributions an explanation carries (PRED-3 "top-k"). */
const EXPLANATION_TOP_K = 5;

/** GET /tasks/:id/explanation (PRED-3 / KAN-40). */
export interface ActivityExplanation {
  taskId: string;
  name: string;
  /**
   * 'abstained': the AI service withheld the prediction, so there is nothing to explain.
   * 'rule' (PRED-23): the ranking is the rule's, and `workRank` is the whole reason.
   */
  status: 'explained' | 'abstained' | 'rule';
  /** Only with status 'rule'. null = the activity is not in the ranking. */
  workRank?: WorkRank | null;
  reliability: string | null;
  abstainReason: string | null;
  note: string | null;
  prediction: {
    lateProbability: number;
    riskLevel: 'low' | 'medium' | 'high';
    modelVersion: string;
  } | null;
  /** Calibrated-probability units: base + all contributions = lateProbability (KAN-130). */
  baseProbability: number | null;
  contributions: {
    feature: string;
    label: string;          // Hebrew domain label - what the UI shows
    labelEn: string;
    value: number | string | null;
    contribution: number;
    direction: 'raises' | 'lowers';
  }[];
}

/** One row of GET /projects/:projectId/predictions (KAN-26). */
export interface ActivityPrediction {
  taskId: string;
  name: string;
  zone: string | null;
  status: TaskStatus;
  lateProbability: number | null;
  riskLevel: 'low' | 'medium' | 'high' | null;
  reliability: string | null;
  predictionBasis: string | null;
  modelVersion: string | null;
  predictedAt: Date | null;
  freshness: PredictionFreshness;
}

@Injectable()
export class TasksService implements OnModuleInit, OnModuleDestroy {
  private readonly log = new Logger(TasksService.name);
  /** PRED-23: the learned model's risk, or the rule while no model passes the gate. */
  private readonly source = rankingSource();
  private readonly refreshDelayMs = envNumber('PREDICTION_REFRESH_DELAY_MS', 3000);
  private readonly refreshIntervalHours = envNumber('PREDICTION_REFRESH_INTERVAL_HOURS', 24);
  private readonly pendingRefresh = new Map<string, NodeJS.Timeout>();
  private periodic?: NodeJS.Timeout;

  constructor(
    @InjectRepository(Task) private repo: Repository<Task>,
    @InjectRepository(Project) private projects: Repository<Project>,
    private predictions: PredictionsService,
    private members: ProjectMembersService,
    private activity: ActivityLogService,
    private notifications: NotificationsService,
  ) {}

  /**
   * TASK-2 — create an activity. Always PLANNED: the client cannot choose a
   * starting status, so no activity can be born "in progress" without an
   * actual start date, and none can be born "blocked" at all.
   */
  async create(dto: CreateTaskDto, actor: TaskActor) {
    const project = await this.requireProject(dto.projectId);

    this.assertZone(project, dto.zone);
    this.assertDateOrder(dto.plannedStart, dto.plannedEnd);
    const assignee = await this.resolveAssignee(project.id, dto.assigneeId);

    const task = await this.repo.save(
      this.repo.create({
        name: dto.name.trim(),
        description: dto.description?.trim() ?? null,
        trade: dto.trade,
        zone: dto.zone,
        plannedStart: dto.plannedStart,
        plannedEnd: dto.plannedEnd,
        estimatedDurationDays: dto.estimatedDurationDays ?? null,
        status: TaskStatus.PLANNED,
        project: { id: project.id } as never,
        assignee: assignee ? ({ id: assignee } as never) : null,
      }),
    );

    this.activity.record({
      projectId: project.id, actorId: actor.userId, entity: 'task',
      entityId: task.id, action: 'task.created', after: { name: task.name, zone: task.zone },
    });
    if (assignee) this.announceAssignment(task, project.id, assignee);
    // A new activity changes its neighbours' project features and needs a number itself.
    this.scheduleRefresh(project.id);

    return this.forResponse(task);
  }

  /**
   * TASK-2 — edit an activity. Status is not editable here; it moves only
   * through changeStatus(), where the transition rules live.
   */
  async update(taskId: string, dto: UpdateTaskDto, actor: TaskActor) {
    const task = await this.requireTask(taskId);
    const project = await this.requireProject(task.project.id);

    this.assertZone(project, dto.zone);
    this.assertDateOrder(
      dto.plannedStart ?? task.plannedStart,
      dto.plannedEnd ?? task.plannedEnd,
    );

    const previousAssignee = task.assignee?.id ?? null;
    const planBefore = { plannedStart: task.plannedStart, plannedEnd: task.plannedEnd };

    if (dto.name !== undefined) task.name = dto.name.trim();
    if (dto.description !== undefined) task.description = dto.description.trim();
    if (dto.trade !== undefined) task.trade = dto.trade;
    if (dto.zone !== undefined) task.zone = dto.zone;
    if (dto.plannedStart !== undefined) task.plannedStart = dto.plannedStart;
    if (dto.plannedEnd !== undefined) task.plannedEnd = dto.plannedEnd;
    if (dto.estimatedDurationDays !== undefined) {
      task.estimatedDurationDays = dto.estimatedDurationDays;
    }
    if (dto.assigneeId !== undefined) {
      const assignee = await this.resolveAssignee(project.id, dto.assigneeId);
      task.assignee = assignee ? ({ id: assignee } as never) : null;
    }

    const planAfter = { plannedStart: task.plannedStart, plannedEnd: task.plannedEnd };
    const planMoved = planBefore.plannedStart !== planAfter.plannedStart
      || planBefore.plannedEnd !== planAfter.plannedEnd;
    // KAN-26: the dates are model inputs; the cached number now describes a
    // plan that no longer exists.
    if (planMoved) task.predictionInputsChangedAt = new Date();

    const saved = await this.repo.save(task);
    if (planMoved) this.scheduleRefresh(project.id);

    /**
     * The audited case of TASK-2: "plan-date edits after execution start are
     * audited". Moving the plan before work starts is ordinary planning;
     * moving it after the crew is on site is how a schedule quietly absorbs a
     * delay, so that edit — and only that edit — leaves a trail with both the
     * old and the new dates.
     */
    if (planMoved && task.actualStart) {
      this.activity.record({
        projectId: project.id, actorId: actor.userId, entity: 'task', entityId: task.id,
        action: 'task.plan_dates_changed_after_start', before: planBefore, after: planAfter,
      });
    }

    if (dto.assigneeId !== undefined && dto.assigneeId !== previousAssignee && dto.assigneeId) {
      this.announceAssignment(saved, project.id, dto.assigneeId);
    }
    return this.forResponse(saved);
  }

  /**
   * TASK-2 — the lifecycle. Illegal transitions are rejected by
   * assertTransition(); the extra rule here is that "ready" means what it says:
   * an activity cannot be declared ready while a predecessor is unfinished
   * (מסמך האפיון §5.2 — "מוכנה להתחלה (כל התלויות הושלמו)").
   */
  async changeStatus(taskId: string, next: TaskStatus, actor: TaskActor) {
    const task = await this.requireTask(taskId);
    const from = task.status;

    assertTransition(from, next);

    if (next === TaskStatus.READY) {
      const { blocked, summary } = this.blockersOf(task);
      if (blocked) {
        // TASK-4: the refusal carries the same named summary the "can I start?"
        // question gets, so the user is never told "no" without being told why.
        throw new ConflictException(`לא ניתן לסמן "מוכנה להתחלה" — ${summary}`);
      }
    }

    task.status = next;
    const today = new Date().toISOString().slice(0, 10);
    if (next === TaskStatus.IN_PROGRESS && !task.actualStart) task.actualStart = today;
    // TODO (DOC-4): completion must also be refused while a required document
    // is unapproved. The gate belongs to the documents epic; the hook is here.
    if (next === TaskStatus.COMPLETED && !task.actualEnd) task.actualEnd = today;

    const saved = await this.repo.save(task);
    // Completion moves the project's completed share - the AI service's
    // cold-start gate - so every number in the project may change with it.
    if (next === TaskStatus.COMPLETED) this.scheduleRefresh(task.project.id);
    this.activity.record({
      projectId: task.project.id, actorId: actor.userId, entity: 'task', entityId: task.id,
      action: 'task.status_changed',
      before: { status: STATUS_LABELS[from] }, after: { status: STATUS_LABELS[next] },
    });
    return this.forResponse(saved);
  }

  /**
   * Deleting an activity others depend on would silently cut the dependency
   * chain, so it is refused and the dependants are named. Work that has
   * already started is not deletable either — that is history, and TASK-7's
   * archiving is the way to put a project away.
   */
  async remove(taskId: string, actor: TaskActor) {
    const task = await this.requireTask(taskId);

    if (task.status === TaskStatus.IN_PROGRESS || task.status === TaskStatus.COMPLETED) {
      throw new ConflictException(
        `לא ניתן למחוק משימה במצב "${STATUS_LABELS[task.status]}" — היא כבר חלק מהיסטוריית הביצוע`,
      );
    }

    const dependants = await this.repo.find({
      where: { predecessors: { id: taskId } },
      select: { id: true, name: true },
    });
    if (dependants.length > 0) {
      throw new ConflictException(
        `לא ניתן למחוק: משימות אחרות תלויות בה — ${dependants.map((t) => t.name).join(', ')}`,
      );
    }

    await this.repo.remove(task);
    this.scheduleRefresh(task.project.id);
    this.activity.record({
      projectId: task.project.id, actorId: actor.userId, entity: 'task',
      entityId: taskId, action: 'task.deleted', before: { name: task.name },
    });
  }

  /**
   * TASK-3 — record that `taskId` waits for `predecessorId` to finish.
   *
   * The whole project graph is loaded first, because a cycle is a property of
   * the graph and not of the two activities in front of us: A→B and B→C are
   * both fine, and C→A is the one that closes the ring.
   */
  async addDependency(taskId: string, predecessorId: string, actor: TaskActor) {
    if (taskId === predecessorId) {
      throw new BadRequestException('משימה אינה יכולה להיות תלויה בעצמה');
    }

    const task = await this.requireTask(taskId);
    const predecessor = await this.requireTask(predecessorId);

    if (task.project.id !== predecessor.project.id) {
      throw new BadRequestException('ניתן ליצור תלות רק בין משימות באותו פרויקט');
    }
    if ((task.predecessors ?? []).some((p) => p.id === predecessorId)) {
      throw new ConflictException('התלות כבר קיימת');
    }

    const all = await this.repo.find({
      where: { project: { id: task.project.id } },
      relations: { predecessors: true },
    });
    const cycle = cyclePathFor(buildWaitsFor(all), taskId, predecessorId);
    if (cycle) {
      const names = new Map(all.map((t) => [t.id, t.name]));
      names.set(task.id, task.name);
      names.set(predecessor.id, predecessor.name);
      throw new ConflictException(
        `לא ניתן ליצור תלות מעגלית: ${describePath(cycle, names)}`,
      );
    }

    task.predecessors = [...(task.predecessors ?? []), predecessor];

    /**
     * A new open predecessor un-readies the activity. "Ready" is a claim that
     * every dependency is finished; leaving it standing while adding an
     * unfinished one would put a crew on site in front of work that has not
     * happened yet.
     */
    if (task.status === TaskStatus.READY && predecessor.status !== TaskStatus.COMPLETED) {
      task.status = TaskStatus.PLANNED;
    }

    const saved = await this.markInputsChanged(task, predecessor.id);
    this.activity.record({
      projectId: task.project.id, actorId: actor.userId, entity: 'task', entityId: task.id,
      action: 'task.dependency_added', after: { predecessorId, predecessor: predecessor.name },
    });
    return this.forResponse(saved);
  }

  async removeDependency(taskId: string, predecessorId: string, actor: TaskActor) {
    const task = await this.requireTask(taskId);
    const before = task.predecessors ?? [];
    const removed = before.find((p) => p.id === predecessorId);
    if (!removed) throw new NotFoundException('התלות לא נמצאה');

    task.predecessors = before.filter((p) => p.id !== predecessorId);
    const saved = await this.markInputsChanged(task, predecessorId);
    this.activity.record({
      projectId: task.project.id, actorId: actor.userId, entity: 'task', entityId: task.id,
      action: 'task.dependency_removed', before: { predecessorId, predecessor: removed.name },
    });
    return this.forResponse(saved);
  }

  /**
   * TASK-3 acceptance criterion: "per-activity predecessor and dependent lists
   * visible". Both directions, because the question a site manager actually
   * asks is not only "what am I waiting for" but "who is waiting for me".
   */
  async dependencies(taskId: string) {
    const task = await this.requireTask(taskId);
    const dependants = await this.repo.find({
      where: { predecessors: { id: taskId } },
      select: { id: true, name: true, status: true },
    });

    return {
      predecessors: (task.predecessors ?? []).map((p) => ({
        id: p.id, name: p.name, status: p.status,
      })),
      dependants: dependants.map((d) => ({ id: d.id, name: d.name, status: d.status })),
    };
  }

  /**
   * One activity, with its computed blocking state (never a stored status).
   * Prediction fields are scoped to the viewer (AUTH-2, KAN-128).
   */
  async findOne(taskId: string, viewer: TaskViewer) {
    const task = await this.requireTask(taskId);
    if (this.source === 'rule') {
      return this.ruleView(task, await this.projectRanking(task.project.id), viewer);
    }
    return { ...scopeTaskForViewer(withFreshness(task), viewer), ...this.blockersOf(task) };
  }

  /**
   * The project's activities, each carrying its own blocking verdict. The
   * board and the Twin badge both need it per row, and computing it here —
   * from data already loaded — costs one query rather than one per activity.
   */
  async findByProject(projectId: string, viewer: TaskViewer) {
    const tasks = await this.repo.find({
      where: { project: { id: projectId } },
      relations: { predecessors: { assignee: true }, assignee: true },
    });
    if (this.source === 'rule') {
      const ranking = rankByDependentWork(tasks);
      return tasks.map((task) => this.ruleView(task, ranking, viewer));
    }
    return tasks.map((task) => ({
      ...scopeTaskForViewer(withFreshness(task), viewer), ...this.blockersOf(task),
    }));
  }

  /**
   * PRED-23: one activity while the rule is shown. No field of the model, and
   * the activity's place in the ranking where this viewer may see it: a
   * subcontractor on their own activities only, as with predictions (AUTH-2).
   */
  private ruleView(task: Task, ranking: Map<string, WorkRank>, viewer: TaskViewer) {
    return {
      ...withoutPrediction(task),
      ...this.blockersOf(task),
      rankingSource: 'rule' as const,
      ...(canSeePrediction(task, viewer) ? { workRank: ranking.get(task.id) ?? null } : {}),
    };
  }

  private async projectRanking(projectId: string) {
    return rankByDependentWork(await this.repo.find({
      where: { project: { id: projectId } },
      relations: { predecessors: true },
    }));
  }

  /** The answer to an edit: the saved activity, without the model's numbers while the rule is shown. */
  private forResponse(task: Task): Task {
    return this.source === 'rule' ? withoutPrediction(task) : task;
  }

  /**
   * TASK-4 — the named answer to "אפשר להתחיל?". Live from the dependency
   * graph on every call: a stored blocking flag goes stale the moment a
   * predecessor is completed in another session.
   */
  async computeBlocked(taskId: string): Promise<BlockingState> {
    const task = await this.requireTask(taskId);
    return this.blockersOf(task);
  }

  /**
   * KAN-26 - GET /projects/:projectId/predictions: the cached risk of every
   * activity the viewer may see, each with its freshness. Never calls the AI
   * service; this is what the board and the Twin colour from.
   * AUTH-2: a subcontractor gets only the activities assigned to them.
   */
  async projectPredictions(projectId: string, viewer: TaskViewer) {
    // PRED-23: there is no prediction to list; the ranking comes with GET /tasks.
    if (this.source === 'rule') {
      return {
        projectId,
        scope: predictionScope(viewer.role) === 'all' ? 'project' : 'own',
        predictions: [] as ActivityPrediction[],
        rankingSource: 'rule' as const,
      };
    }
    const tasks = await this.repo.find({
      where: { project: { id: projectId } },
      relations: { assignee: true },
      order: { plannedStart: 'ASC', name: 'ASC' },
    });
    const scope = predictionScope(viewer.role) === 'all' ? 'project' : 'own';
    return {
      projectId,
      scope,
      predictions: tasks
        .filter((t) => canSeePrediction(t, viewer))
        .map(toActivityPrediction),
    };
  }

  /**
   * KAN-26 - POST /projects/:projectId/predictions/refresh: recompute the whole
   * project now ("on demand"), then answer like the GET. With the AI service
   * down the answer is 503 carrying the last numbers held, flagged stale
   * (PRED-5 / NFR-REL-1), the same contract as POST /tasks/:id/predict.
   */
  async refreshProjectPredictionsFor(projectId: string, viewer: TaskViewer) {
    // PRED-23: the rule is computed on every read, so there is nothing to refresh.
    if (this.source === 'rule') return { ...(await this.projectPredictions(projectId, viewer)), updated: 0 };
    const { updated, aiAvailable } = await this.refreshProjectPredictions(projectId);
    const view = await this.projectPredictions(projectId, viewer);
    if (!aiAvailable) {
      throw new ServiceUnavailableException({
        statusCode: 503,
        message: 'שירות החיזוי אינו זמין כרגע; מוצגות התחזיות האחרונות שחושבו',
        stale: true,
        lastKnown: view,
      });
    }
    return { ...view, updated };
  }

  onModuleInit() {
    if (this.refreshIntervalHours > 0) {
      this.periodic = setInterval(
        () => void this.refreshAllProjects(),
        this.refreshIntervalHours * 3_600_000,
      );
      this.periodic.unref?.();
    }
  }

  onModuleDestroy() {
    if (this.periodic) clearInterval(this.periodic);
    for (const timer of this.pendingRefresh.values()) clearTimeout(timer);
    this.pendingRefresh.clear();
  }

  /** The scheduled pass: every live project, one at a time. */
  async refreshAllProjects() {
    const projects = await this.projects.find({
      where: { deletedAt: IsNull() }, select: { id: true },
    });
    for (const { id } of projects) {
      try {
        const { aiAvailable } = await this.refreshProjectPredictions(id);
        if (!aiAvailable) return; // the service is down; the next pass retries
      } catch (e) {
        this.log.warn(`scheduled prediction refresh failed for ${id}: ${(e as Error).message}`);
      }
    }
  }

  /**
   * KAN-26 "refreshed on dependency change": coalesce edits into one recompute
   * per project, PREDICTION_REFRESH_DELAY_MS after the last one. Fire and
   * forget - the edit has already succeeded, and a failed refresh leaves the
   * rows stale, which is exactly what they then claim to be.
   */
  scheduleRefresh(projectId: string) {
    if (this.refreshDelayMs < 0) return;
    const previous = this.pendingRefresh.get(projectId);
    if (previous) clearTimeout(previous);
    const timer = setTimeout(() => {
      this.pendingRefresh.delete(projectId);
      this.refreshProjectPredictions(projectId).catch((e) =>
        this.log.warn(`prediction refresh failed for ${projectId}: ${(e as Error).message}`));
    }, this.refreshDelayMs);
    timer.unref?.();
    this.pendingRefresh.set(projectId, timer);
  }

  /**
   * A dependency feeds the model on both of its ends: the successor gains or
   * loses a predecessor, the predecessor a successor. Both rows are marked;
   * the predecessor through a one-column update so its own relations are untouched.
   */
  private async markInputsChanged(task: Task, otherId: string) {
    const now = new Date();
    task.predictionInputsChangedAt = now;
    const saved = await this.repo.save(task);
    await this.repo.update(otherId, { predictionInputsChangedAt: now });
    this.scheduleRefresh(task.project.id);
    return saved;
  }

  // ---- internal helpers --------------------------------------------------

  private blockersOf(task: Task): BlockingState {
    return blockingState(task.predecessors ?? [], this.documentBlockers(task));
  }

  /**
   * The second half of TASK-4 — "מסמך נדרש שטרם אושר". The documents epic
   * (DOC-1..DOC-4) does not exist yet, so this returns nothing and every
   * activity is judged on its dependencies alone. DOC-4 fills it in and the
   * summary sentence gains its "ממתין לאישור: …" half with no other change:
   * blocking.ts already renders both halves and the tests already cover the
   * rendering.
   */
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  private documentBlockers(_task: Task): Blocker[] {
    return [];
  }

  private async requireTask(taskId: string) {
    const task = await this.repo.findOne({
      where: { id: taskId },
      // predecessors carry their assignee: TASK-4 names who owns the blocker.
      relations: { project: true, assignee: true, predecessors: { assignee: true } },
    });
    if (!task) throw new NotFoundException('המשימה לא נמצאה');
    return task;
  }

  private async requireProject(projectId: string) {
    const project = await this.projects.findOne({
      where: { id: projectId, deletedAt: IsNull() },
    });
    if (!project) throw new NotFoundException('הפרויקט לא נמצא');
    return project;
  }

  /** TASK-1 owns the building; an activity may only sit in a zone it defines. */
  private assertZone(project: Project, zone?: string) {
    if (zone === undefined) return;
    if (!zoneExists(project.layout, zone)) {
      throw new BadRequestException('האזור אינו קיים במבנה הפרויקט');
    }
  }

  /** מסמך האפיון §5.1: "רק חברי הפרויקט מוצעים". */
  private async resolveAssignee(projectId: string, assigneeId?: string) {
    if (!assigneeId) return null;
    const membership = await this.members.findActiveMembership(projectId, assigneeId);
    if (!membership) {
      throw new BadRequestException('ניתן לשבץ רק חבר פרויקט פעיל');
    }
    return assigneeId;
  }

  private announceAssignment(task: Task, projectId: string, userId: string) {
    this.notifications.taskAssigned({
      userId, projectId, taskId: task.id, taskName: task.name,
    });
    this.activity.record({
      projectId, actorId: userId, entity: 'task', entityId: task.id,
      action: 'task.assigned', after: { assigneeId: userId },
    });
  }

  private assertDateOrder(start?: string | null, end?: string | null) {
    if (start && end && new Date(end) < new Date(start)) {
      throw new BadRequestException('תאריך הסיום המתוכנן מוקדם מתאריך ההתחלה');
    }
  }

  /**
   * Refresh AI predictions for a WHOLE project via the PRED-9 contract:
   * the backend ships raw entities (tasks, dependencies, dates) to
   * POST /predict/project and never computes a feature itself. Dependency
   * features (upstream/downstream reach) require the full graph, which is
   * why prediction is a project-level operation.
   *
   * completed_share is reliability METADATA (not a model feature): it drives
   * the AI service's cold-start gate — young projects come back flagged
   * low_transfer_prior (or withheld, per service policy).
   */
  async refreshProjectPredictions(projectId: string) {
    const { tasks, payload } = await this.projectGraph(projectId);
    if (tasks.length === 0) return { updated: 0, results: [] as ProjectPrediction[], aiAvailable: true };

    const results = await this.predictions.predictProject(payload);
    // NFR-REL-1: the platform keeps working; the caller decides how to tell the user.
    if (!results) return { updated: 0, results: [] as ProjectPrediction[], aiAvailable: false };

    const byId = new Map(tasks.map((t) => [t.id, t]));
    const now = new Date();
    let updated = 0;
    for (const r of results) {
      const task = byId.get(r.task_id);
      if (!task) continue;
      task.lastPredictionAttemptAt = now;
      if (r.prediction) {
        // TASK-5 traceability: every displayed number is attributable to a
        // model version and a time — so the time moves only with the number.
        task.lateProbability = r.prediction.late_probability;
        task.riskLevel = r.prediction.risk_level;
        task.modelVersion = r.prediction.model_version;
        task.reliability = r.reliability;
        task.predictionBasis = r.basis ?? null;
        task.predictedAt = now;
        task.lastPredictionOutcome = 'stored';
        updated += 1;
      } else {
        // KAN-127: abstention (COLD_START_POLICY=abstain). The previous number,
        // its predictedAt and its reliability stay as they were; only the
        // outcome records that there is no current prediction.
        task.lastPredictionOutcome = 'abstained';
      }
      await this.repo.save(task);
    }
    return { updated, results, aiAvailable: true };
  }

  /**
   * The PRED-9 payload for a whole project: raw tasks, dependencies and dates,
   * never a feature. Shared by predictions and explanations so both see the
   * same graph and therefore the same number.
   */
  private async projectGraph(projectId: string) {
    const tasks = await this.repo.find({
      where: { project: { id: projectId } },
      relations: { predecessors: true },
    });
    const completed = tasks.filter((t) => t.status === TaskStatus.COMPLETED).length;
    const payload: ProjectGraphPayload = {
      project: { completed_share: tasks.length ? completed / tasks.length : 0 },
      tasks: tasks.map((t) => ({
        id: t.id,
        planned_start: t.plannedStart ?? null,
        planned_finish: t.plannedEnd ?? null,
        type: 'task',
      })),
      dependencies: tasks.flatMap((t) =>
        (t.predecessors ?? []).map((p) => ({ predecessor_id: p.id, successor_id: t.id })),
      ),
    };
    return { tasks, payload };
  }

  /**
   * PRED-3 / KAN-40 - GET /tasks/:id/explanation: why this activity carries
   * its risk, in domain language. Computed on demand from the whole project
   * graph (the AI service needs the neighbours too); nothing is cached.
   * AUTH-2: a subcontractor gets explanations for their own activities only,
   * the same rule as their predictions.
   */
  async explain(taskId: string, viewer: TaskViewer): Promise<ActivityExplanation> {
    const task = await this.requireTask(taskId);
    if (!canSeePrediction(task, viewer)) {
      throw new ForbiddenException('קבלן משנה רשאי לראות הסברים לתחזיות של המשימות שלו בלבד');
    }
    if (this.source === 'rule') {
      // PRED-23: no SHAP for the rule; the reason is the rule itself. No AI call.
      return {
        taskId,
        name: task.name,
        status: 'rule',
        workRank: (await this.projectRanking(task.project.id)).get(taskId) ?? null,
        reliability: null,
        abstainReason: null,
        note: null,
        prediction: null,
        baseProbability: null,
        contributions: [],
      };
    }
    const { payload } = await this.projectGraph(task.project.id);
    const results = await this.predictions.explainProject(payload, [taskId], EXPLANATION_TOP_K);
    if (!results) {
      throw new ServiceUnavailableException('שירות החיזוי אינו זמין כרגע ולכן לא ניתן להציג הסבר');
    }
    const r = results.find((x) => x.task_id === taskId);
    const e = r?.explanation ?? null;
    return {
      taskId,
      name: task.name,
      status: e ? 'explained' : 'abstained',
      reliability: r?.reliability ?? null,
      abstainReason: r?.abstain_reason ?? null,
      note: r?.note ?? null,
      prediction: e
        ? {
          lateProbability: e.prediction.late_probability,
          riskLevel: e.prediction.risk_level,
          modelVersion: e.prediction.model_version,
        }
        : null,
      baseProbability: e?.base_probability ?? null,
      contributions: (e?.top_contributions ?? []).map((c) => ({
        feature: c.feature,
        label: c.label_he,
        labelEn: c.label_en,
        value: c.value,
        contribution: c.contribution,
        direction: c.contribution >= 0 ? 'raises' : 'lowers',
      })),
    };
  }

  /**
   * Single-task refresh keeps its route (POST /tasks/:id/predict) but refreshes
   * the whole project — dependency features make prediction inherently
   * project-scoped — and returns this task's entry.
   */
  async refreshPrediction(taskId: string, role?: ProjectRole, userId?: string) {
    const task = await this.repo.findOne({
      where: { id: taskId },
      relations: { project: true, assignee: true },
    });
    if (!task) throw new NotFoundException('Task not found');

    // AUTH-2: "subcontractors see risk predictions and explanations for own
    // tasks only". A row-level scope, so it cannot live in the matrix.
    if (role && predictionScope(role) === 'own' && task.assignee?.id !== userId) {
      throw new ForbiddenException('קבלן משנה רשאי לראות תחזיות למשימות שלו בלבד');
    }
    if (this.source === 'rule') {
      return { task: task.name, prediction: null, reliability: null, rankingSource: 'rule' as const };
    }
    const { results, aiAvailable } = await this.refreshProjectPredictions(task.project.id);
    if (!aiAvailable) {
      // PRED-5 / NFR-REL-1: say plainly that the service is down, and hand back
      // the last number we hold - marked stale, never shown as current.
      throw new ServiceUnavailableException({
        statusCode: 503,
        message: task.predictedAt
          ? 'שירות החיזוי אינו זמין כרגע; מוצגת התחזית האחרונה שחושבה'
          : 'שירות החיזוי אינו זמין כרגע ועדיין אין תחזית למשימה הזו',
        stale: true,
        lastKnown: task.predictedAt
          ? {
            lateProbability: task.lateProbability,
            riskLevel: task.riskLevel,
            reliability: task.reliability,
            modelVersion: task.modelVersion,
            predictedAt: task.predictedAt,
          }
          : null,
      });
    }
    const mine = results.find((r) => r.task_id === taskId) ?? null;
    return { task: task.name, prediction: mine?.prediction ?? null, reliability: mine?.reliability ?? null };
  }
}

/** Response copy with the computed freshness (scoped like the number itself). */
function withFreshness<T extends Task>(task: T): T & { predictionFreshness: PredictionFreshness } {
  return { ...task, predictionFreshness: predictionFreshness(task) };
}

function toActivityPrediction(t: Task): ActivityPrediction {
  return {
    taskId: t.id,
    name: t.name,
    zone: t.zone ?? null,
    status: t.status,
    lateProbability: t.lateProbability ?? null,
    riskLevel: t.riskLevel ?? null,
    reliability: t.reliability ?? null,
    predictionBasis: t.predictionBasis ?? null,
    modelVersion: t.modelVersion ?? null,
    predictedAt: t.predictedAt ?? null,
    freshness: predictionFreshness(t),
  };
}
