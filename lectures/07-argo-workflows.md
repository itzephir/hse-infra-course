# Лекция 7. Оркестрация процессов с помощью Argo Workflows

[К содержанию курса](../README.md) · [Предыдущая лекция](06-gitops.md) · [Следующая лекция](08-platform-security.md)

Тема: запуски Workflow, DAG, параметры, артефакты, повторы, расписания и события. Дата на слайдах: 17.11.2026. Источник: `Л7.pdf`, 21 слайд; автор PDF - Максим Новосельцев.

Конспект следует презентации; определения и связи изложены своими словами. Номера слайдов указаны по разделам. Примеры адаптированы, неполные фрагменты отмечены отдельно. Дополнительные уточнения сопровождаются ссылками на документацию. Команды не выполнялись на кластере; для запуска примеров нужны установленные CRD, контроллеры и настроенные права.

## 1. Зачем оркестрировать обработку

Слайды 1-2.

Ночной отчёт стартовал в 02:00, выгрузка данных готова к 04:10, но к 07:00 итогового отчёта нет. Одного факта запуска контейнера недостаточно, чтобы понять, что произошло.

Нужно видеть отдельные задачи, их зависимости и результаты:

- закончилась ли подготовка данных;
- прошла ли проверка;
- выполнился ли расчёт;
- можно ли повторить неудачную операцию;
- не приведёт ли повтор к двойной публикации.

**Оркестрация процесса** описывает порядок выполнения задач и управление их запуском. Argo Workflows хранит состояние конкретного выполнения и связывает его с задачами в Kubernetes.

## 2. Argo CD, Argo Workflows и Argo Events

Слайд 3.

| Инструмент | За что отвечает | Пример |
| --- | --- | --- |
| Argo CD | Доставляет желаемую конфигурацию из Git | Применить WorkflowTemplate |
| Argo Workflows | Выполняет конкретный процесс и отслеживает его задачи | Построить отчёт за 16 ноября |
| Argo Events | Принимает события и инициирует действия | Запустить обработку после готовности выгрузки |

Инструменты могут работать вместе: Argo CD из [лекции 6](06-gitops.md) доставляет определения, Argo Events создаёт запуск по событию, Argo Workflows выполняет граф задач. Успешная синхронизация конфигурации ещё не означает, что отчёт сформирован.

## 3. От Workflow до Pod

Слайд 4.

```text
Workflow в Kubernetes API
  -> Workflow controller читает описание и зависимости
  -> создаёт Pod для готовых контейнерных задач
  -> Kubernetes размещает и запускает Pod
  -> результаты задач попадают в статус Workflow
```

Kubernetes управляет жизненным циклом Pod, а контроллер Argo - порядком выполнения процесса. Сам DAG является описанием связей; вычисления выполняются в контейнерах его задач.

Статус запуска и логи задачи отвечают на разные вопросы: первый показывает, где остановился процесс, вторые помогают установить причину.

## 4. Workflow: один конкретный запуск

Слайд 5.

**Workflow** - Kubernetes-объект с описанием и состоянием отдельного выполнения. Минимальный пример выводит дату отчёта:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Workflow
metadata:
  generateName: print-date-
spec:
  entrypoint: print-date
  arguments:
    parameters:
      - name: report-date
        value: "2026-11-16"
  templates:
    - name: print-date
      container:
        image: alpine:3.22
        command: [echo]
        args: ["{{workflow.parameters.report-date}}"]
```

| Поле | Смысл |
| --- | --- |
| `generateName` | Префикс, по которому API создаёт уникальное имя запуска |
| `entrypoint` | Имя начального шаблона из `templates` |
| `arguments.parameters` | Значения параметров этого запуска |
| `templates` | Операции или способы композиции задач |
| `container` | Образ, команда и аргументы контейнерной задачи |

`{{workflow.parameters.report-date}}` подставляет параметр Workflow. Каждое создание такого объекта даёт отдельный запуск со своим статусом. Для YAML с `generateName` используют создание объекта, например `kubectl create -f workflow.yaml`, а не обновление одного постоянного объекта через `apply`.

## 5. WorkflowTemplate: переиспользуемое определение

Слайд 6.

**WorkflowTemplate** хранит определение процесса для разных запусков. Внутренний элемент списка `templates` и объект вида `WorkflowTemplate` - разные уровни описания.

Полный шаблон простого процесса:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: WorkflowTemplate
metadata:
  name: print-date
spec:
  entrypoint: print-date
  arguments:
    parameters:
      - name: report-date
        value: "2026-11-16"
  templates:
    - name: print-date
      container:
        image: alpine:3.22
        command: [echo]
        args: ["{{workflow.parameters.report-date}}"]
```

Новый Workflow выбирает определение и переопределяет дату:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Workflow
metadata:
  generateName: print-date-
spec:
  workflowTemplateRef:
    name: print-date
  arguments:
    parameters:
      - name: report-date
        value: "2026-11-17"
```

`workflowTemplateRef.name` совпадает с `metadata.name` шаблона. Здесь оба объекта находятся в одном namespace. Само создание WorkflowTemplate не запускает обработку: для выполнения создаётся Workflow. [Документация о WorkflowTemplate](https://argo-workflows.readthedocs.io/en/latest/workflow-templates/).

## 6. Container, script, steps и DAG

Слайды 7-8.

| Способ | Когда удобен |
| --- | --- |
| `container` | Одна операция, реализованная командой контейнера |
| `script` | Одна операция со встроенным исходным текстом скрипта |
| `steps` | Последовательность групп; внутри группы задачи могут выполняться параллельно |
| `dag` | Граф с индивидуальными зависимостями, ветвлением и слиянием |

**DAG** - направленный ациклический граф: задачи связаны зависимостями без циклов. Граф ночного отчёта:

```text
           +-> validate --+
prepare ---+              +-> publish
           +-> aggregate -+
```

`prepare` создаёт CSV. `validate` проверяет суммы, `aggregate` считает итог. Обе ветви зависят от подготовки и могут выполняться параллельно. `publish` разрешён только после успешного завершения обеих ветвей.

## 7. Условия зависимостей и failFast

Слайды 9, 15.

Фрагмент `WorkflowTemplate.spec.templates`; реализации контейнеров и передача файлов пока опущены:

```yaml
- name: report
  dag:
    failFast: false
    tasks:
      - name: prepare
        template: prepare-csv
      - name: validate
        template: validate-csv
        depends: prepare.Succeeded
      - name: aggregate
        template: aggregate-csv
        depends: prepare.Succeeded
      - name: publish
        template: publish-report
        depends: "validate.Succeeded && aggregate.Succeeded"
```

`template` выбирает реализацию задачи. `depends` определяет, при каких результатах других задач её можно запустить. `failFast: false` позволяет независимой ветви продолжить выполнение при ошибке соседней; зависимости при этом сохраняются.

Если проверка обнаружила отрицательную сумму:

| Задача | Результат |
| --- | --- |
| `prepare` | `Succeeded`: CSV создан |
| `validate` | `Failed`: данные не прошли проверку |
| `aggregate` | Может завершиться независимо от проверки |
| `publish` | Не выполняется, потому что условие `depends` ложно |

Уточнение: ложное условие `depends` даёт узлу результат `Omitted`; `Skipped` относится к ложному `when`. Разрешение независимой ветви завершиться не превращает весь запуск в успешный. [Условия depends](https://argo-workflows.readthedocs.io/en/latest/enhanced-depends-logic/).

## 8. Дата обработки как параметр

Слайд 10.

Дата отчёта отделяется от момента запуска. Сегодня можно пересчитать вчерашние данные или исправить отчёт за прошлую неделю.

Фрагмент контейнерного шаблона `prepare-csv` передаёт параметр скрипту через окружение:

```yaml
name: prepare-csv
script:
  image: python:3.12-alpine
  command: [python]
  env:
    - name: REPORT_DATE
      value: "{{workflow.parameters.report-date}}"
  source: |
    import os
    from datetime import date

    report_date = date.fromisoformat(os.environ["REPORT_DATE"])
    print(f"Preparing report for {report_date}")
```

Этот фрагмент только показывает чтение параметра и не создаёт CSV. Саму выгрузку определяет код задачи. Одна и та же дата может участвовать в нескольких Workflow: уникальное имя запуска не предотвращает повторную обработку одних данных.

## 9. Передача файла: output, argument, input

Слайды 11-13.

Файловая система одного Pod не становится доступна другому Pod автоматически. **Артефакт** - файл или набор файлов, которые задача объявляет своим результатом либо входом.

```text
prepare-csv                    задача validate                 validate-csv
outputs.artifacts.sales-csv -> arguments.artifacts.from -> inputs.artifacts.source-csv
/tmp/sales.csv                                                /input/sales.csv
```

Три связанных фрагмента одного WorkflowTemplate:

```yaml
# Элемент spec.templates: производитель файла
- name: prepare-csv
  # script создаёт /tmp/sales.csv; реализация опущена
  outputs:
    artifacts:
      - name: sales-csv
        path: /tmp/sales.csv

# Элемент spec.templates: потребитель файла
- name: validate-csv
  inputs:
    artifacts:
      - name: source-csv
        path: /input/sales.csv
  # script читает /input/sales.csv; реализация опущена

# Элемент spec.templates: связь задач в DAG
- name: report
  dag:
    tasks:
      - name: prepare
        template: prepare-csv
      - name: validate
        template: validate-csv
        depends: prepare.Succeeded
        arguments:
          artifacts:
            - name: source-csv
              from: "{{tasks.prepare.outputs.artifacts.sales-csv}}"
```

В `from` используется **имя задачи** `prepare`, а не имя её шаблона `prepare-csv`. `name: source-csv` заполняет одноимённый вход получателя. Имя и путь выходного файла могут отличаться от имени и пути на входе.

Для такого обмена нужно настроенное **artifact repository**, например S3-совместимое хранилище, и права на него. Одна строка `path` описывает локальный файл, а не место его долговременного хранения. [Передача артефактов](https://argo-workflows.readthedocs.io/en/latest/walk-through/artifacts/).

Для ветви `aggregate` передачу CSV описывают аналогично. Зависимость запуска и передача данных задаются отдельно: `depends` не копирует файл.

## 10. templateRef: библиотека задач и отдельный граф

Слайд 14.

Реализации задач можно вынести в WorkflowTemplate `sales-jobs`, а граф оставить в `daily-sales`.

Фрагмент DAG внутри `daily-sales`:

```yaml
tasks:
  - name: prepare
    templateRef:
      name: sales-jobs
      template: prepare-csv
  - name: validate
    depends: prepare.Succeeded
    templateRef:
      name: sales-jobs
      template: validate-csv
    arguments:
      artifacts:
        - name: source-csv
          from: "{{tasks.prepare.outputs.artifacts.sales-csv}}"
```

Объект `sales-jobs` должен существовать в том же namespace и содержать шаблоны с указанными входами и выходами. Один YAML-файл может описывать несколько объектов, но в Kubernetes это два отдельных WorkflowTemplate.

| Ссылка | Что выбирает |
| --- | --- |
| `workflowTemplateRef` в Workflow | Определение процесса для запуска целиком |
| `templateRef` в задаче | Конкретный шаблон из другого WorkflowTemplate |

Ссылка на библиотеку задач сама по себе не создаёт второй независимый Workflow: задачи входят в текущий запуск. [Переиспользование шаблонов](https://argo-workflows.readthedocs.io/en/latest/workflow-templates/).

## 11. Повторы и временные ошибки

Слайд 16.

Повтор полезен, если временно недоступна зависимость. Некорректный CSV требует исправления данных, а не множества одинаковых попыток.

Фрагмент шаблона `validate-csv`:

```yaml
name: validate-csv
retryStrategy:
  limit: "2"
  retryPolicy: OnFailure
  expression: "asInt(lastRetry.exitCode) == 75"
  backoff:
    duration: "5s"
    factor: "2"
# inputs и script опущены
```

- `limit: "2"` разрешает до двух повторов после первой попытки.
- `OnFailure` рассматривает неуспешное завершение задачи.
- `expression` дополнительно разрешает повтор только для кода `75`.
- `backoff` увеличивает задержку между повторами.

Коды `75` для временной ошибки и `2` для ошибки данных - договорённость кода в примере. Argo не выводит этот смысл из числа самостоятельно. Политика и выражение должны одновременно разрешать повтор. [Документация о retries](https://argo-workflows.readthedocs.io/en/latest/retries/).

После исправления исходных данных в сценарии лекции создаётся новый запуск. Для операций с внешними эффектами, особенно публикации, дополнительно нужна идемпотентность: повтор не должен создавать вторую копию результата. Например, результат можно связывать с датой отчёта и версией входных данных.

## 12. CronWorkflow: запуск по расписанию

Слайд 17.

**CronWorkflow** создаёт Workflow по cron-расписанию. Адаптированный пример со слайда:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: CronWorkflow
metadata:
  name: nightly-sales
spec:
  schedules: ["0 2 * * *"]
  timezone: Europe/Moscow
  concurrencyPolicy: Forbid
  suspend: true
  workflowSpec:
    workflowTemplateRef:
      name: daily-sales
    arguments:
      parameters:
        - name: scheduled-time
          value: "{{workflow.scheduledTime}}"
```

| Поле | Значение |
| --- | --- |
| `schedules` | Ежедневно в 02:00 |
| `timezone` | Время интерпретируется по Москве |
| `concurrencyPolicy: Forbid` | Не создавать очередной запуск этого CronWorkflow, пока предыдущий активен |
| `suspend: true` | Расписание приостановлено; автоматические запуски не создаются |
| `workflowSpec` | Описание создаваемого Workflow |

17 ноября в 02:00 планируется отчёт за 16 ноября. **Расписание само не вычисляет дату отчёта.** Здесь `daily-sales` должен принимать `scheduled-time` и получать предыдущий календарный день в `Europe/Moscow`. Это адаптация интерфейса: вариант с обязательным `report-date` из ручного запуска нельзя подключить без соответствующего изменения шаблона.

`workflow.scheduledTime` обозначает плановое время в RFC 3339 и доступен для запусков CronWorkflow; это не дата готовности данных. `Forbid` не блокирует независимый ручной Workflow с той же датой. [Переменные Workflow](https://argo-workflows.readthedocs.io/en/latest/variables/), [настройки CronWorkflow](https://argo-workflows.readthedocs.io/en/latest/cron-workflows/).

## 13. Argo Events: запуск по готовности данных

Слайд 18.

Вместо фиксированного времени запуск можно связать с событием «выгрузка готова»:

```text
Webhook -> EventSource -> EventBus -> Sensor -> создание Workflow
```

| Объект | Роль |
| --- | --- |
| EventSource | Принимает событие от внешнего источника |
| EventBus | Передаёт события внутри Argo Events |
| Sensor | Проверяет зависимости по событиям и выполняет trigger |
| Workflow | Выполняет обработку |

Связанные фрагменты со слайда:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: EventSource
metadata:
  name: sales-ingress
spec:
  webhook:
    ready:
      endpoint: /sales-ready
      method: POST
      port: "12000"
  # service и другие настройки опущены
---
apiVersion: argoproj.io/v1alpha1
kind: Sensor
metadata:
  name: sales-ready
spec:
  dependencies:
    - name: incoming
      eventSourceName: sales-ingress
      eventName: ready
  # ServiceAccount и trigger создания Workflow опущены
```

`eventSourceName` выбирает объект источника, `eventName` - событие `ready` в его конфигурации. Это не готовая установка: нужны EventBus, доступный webhook, trigger и права Sensor на создание Workflow. Также нужно определить, как событие передаёт дату обработки и как обрабатываются повторные уведомления.

## 14. Эксплуатация и поиск сбоя

Слайд 19.

| Область | Что определить |
| --- | --- |
| Доступы | ServiceAccount задач, права на API, артефакты и секреты |
| Ресурсы | Requests и limits, допустимый параллелизм и максимальное время выполнения |
| Наблюдаемость | Фазы Workflow и задач, логи Pod, очередь и свежесть отчёта |
| Хранение | Срок жизни Pod, истории запусков и промежуточных артефактов |

Примеры команд просмотра, дополнительно к слайду:

```bash
kubectl get workflows.argoproj.io -n reports
kubectl get workflow sales-run -n reports -o yaml
kubectl get pods -n reports -l workflows.argoproj.io/workflow=sales-run
kubectl describe pod task-pod -n reports
kubectl logs task-pod -n reports -c main
```

`sales-run` и `task-pod` заменяют реальными именами. Последовательность диагностики: найти неуспешный узел графа, проверить Pod и события Kubernetes, прочитать лог задачи, проверить входные параметры и доступность артефакта.

Успешное завершение задачи полезно сопоставлять с результатом процесса: появился ли отчёт за нужную дату и доступны ли его данные потребителю. Настройки учётных записей и секретов разбираются в [лекции 8](08-platform-security.md).

## 15. Argo Workflows, Airflow и другие инструменты

Слайды 20-21.

Сравнение для сценария отчёта из лекции:

| Вопрос | Argo Workflows | Apache Airflow |
| --- | --- | --- |
| Описание процесса | DAG и шаблоны в YAML | DAG и задачи в Python |
| Выполнение | Контейнерные задачи в Pod | Зависит от оператора и конфигурации; возможно выполнение в Pod |
| Передача CSV | Артефакт, например через S3 | Файл в S3, ссылка или ключ через XCom |
| Пересчёт недели | Набор запусков с явными датами | Backfill по интервалам данных |
| Поиск сбоя | Workflow, узел графа, Pod | DAG Run, Task Instance, лог |

В таблице показан способ передачи файла, а не требование хранить сам CSV в XCom.

Другие варианты со слайда:

| Инструмент | Типичный процесс |
| --- | --- |
| Kubernetes Job / CronJob | Одна команда или простой периодический контейнер |
| Tekton | Сборка, тесты и публикация, связанные с изменениями кода |
| Kubeflow Pipelines | ML-пайплайны с Python SDK, компонентами и кешированием |
| Temporal | Длительные бизнес-процессы с ожиданиями и восстановлением состояния |

Для запоминания: WorkflowTemplate хранит переиспользуемое определение, Workflow - отдельное выполнение, DAG - зависимости, parameters - значения, artifacts - передаваемые файлы, CronWorkflow и Argo Events - способы инициировать запуск.
