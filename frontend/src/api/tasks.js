/**
 * Tasks endpoints — backend/src/tasks/tasks.controller.ts (all require a JWT and project membership).
 *   GET    /tasks?projectId=                    the project's activities, each with its blocking verdict
 *                                               (blocked, blockers, summary) and the viewer-scoped prediction, or with
 *                                               rankingSource 'rule' the rule's `workRank` (PRED-23)
 *   GET    /tasks/:id                           one activity, same shape
 *   POST   /tasks { projectId, name, zone, trade, ... }  TASK-2 (MANAGE_TASKS); always created as "planned"
 *   PATCH  /tasks/:id { changed fields }        TASK-2 (MANAGE_TASKS); null clears a date or the assignee
 *   DELETE /tasks/:id                           TASK-2 (MANAGE_TASKS); 409 once started, or while others depend on it
 *   POST   /tasks/:id/status { status }         TASK-2 lifecycle move (MANAGE_TASKS); 409 + named
 *                                               blockers when "ready" is refused (TASK-4)
 *   POST   /tasks/:id/dependencies { predecessorId }    TASK-3 (MANAGE_TASKS); cycles refused
 *   DELETE /tasks/:id/dependencies/:predecessorId       TASK-3 (MANAGE_TASKS)
 *   GET    /tasks/:id/explanation               PRED-3 (KAN-40): why the CURRENT plan of this activity is at risk;
 *                                               status 'explained' | 'abstained'; 403 for a subcontractor on
 *                                               someone else's activity; 503 while the AI service is down
 */
export function tasksApi(client) {
  const id = (x) => encodeURIComponent(x);
  return {
    list: (projectId) => client.get(`/tasks?projectId=${id(projectId)}`),
    get: (taskId) => client.get(`/tasks/${id(taskId)}`),
    create: (body) => client.post('/tasks', body),
    update: (taskId, body) => client.patch(`/tasks/${id(taskId)}`, body),
    remove: (taskId) => client.del(`/tasks/${id(taskId)}`),
    explanation: (taskId) => client.get(`/tasks/${id(taskId)}/explanation`),
    changeStatus: (taskId, status) => client.post(`/tasks/${id(taskId)}/status`, { status }),
    addDependency: (taskId, predecessorId) =>
      client.post(`/tasks/${id(taskId)}/dependencies`, { predecessorId }),
    removeDependency: (taskId, predecessorId) =>
      client.del(`/tasks/${id(taskId)}/dependencies/${id(predecessorId)}`),
  };
}
