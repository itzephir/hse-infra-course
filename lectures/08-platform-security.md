# Лекция 8. Безопасность платформы: доступ и управление секретами

[К содержанию курса](../README.md) · [Предыдущая лекция](07-argo-workflows.md) · [Следующая лекция](09-infrastructure-monitoring.md)

Тема: LDAP и OIDC, сертификаты, ServiceAccount, RBAC, Kubernetes Secrets, SOPS, Sealed Secrets и Vault. Дата на слайдах: 24.11.2026. Источник: `Л8.pdf`, 36 слайдов; курс Максима Новосельцева.

Конспект следует презентации; определения и связи изложены своими словами. Номера слайдов указаны по разделам. Примеры адаптированы, неполные фрагменты отмечены отдельно. Дополнительные уточнения сопровождаются ссылками на документацию. Команды не выполнялись на кластере; пароли и адреса в примерах вымышленные, ключи обозначены заполнителями.

## 1. Участники процесса и их идентичности

Слайды 1-3.

В [лекции 7](07-argo-workflows.md) процесс строил ночной отчёт. Теперь ему нужно прочитать продажи из PostgreSQL. Git хранит конфигурацию, Argo CD доставляет её в кластер, приложение получает данные, а база проверяет его учётные данные.

Участники используют разные идентичности:

| Участник | Как представляется |
| --- | --- |
| Разработчик | Корпоративная учётная запись; в примере вход через Keycloak и OIDC |
| Argo CD | Собственная настроенная идентичность для доступа к Kubernetes API |
| Приложение в Pod | ServiceAccount в Kubernetes |
| Сервис отчётов в PostgreSQL | Отдельная учётная запись базы данных |

**Аутентификация** устанавливает, кто пришёл. **Авторизация** определяет, какие действия ему разрешены. Учётная запись Kubernetes сама по себе не даёт прав в PostgreSQL: это отдельная система доступа.

## 2. LDAP, корпоративный каталог и Keycloak

Слайды 4-6.

**LDAP** - протокол обращения к каталогу. Сам каталог хранит записи о сотрудниках, отделах и группах доступа. Например, Keycloak ищет пользователя Анну и проверяет её членство в `data-readers`.

| Система | Назначение в лекции |
| --- | --- |
| Microsoft Active Directory Domain Services | Пользователи, группы и компьютеры Windows-домена; доступ к каталогу через LDAP |
| OpenLDAP | LDAP-каталог |
| FreeIPA | Централизованный вход и политики для Linux, включая работу с каталогом |
| Samba AD DC | Совместимая с Active Directory реализация контроллера домена |
| Keycloak | Связывает корпоративный каталог с входом в приложения по OIDC |

Цепочка входа:

```text
Пользователь -> Keycloak -> LDAP-каталог / Active Directory
                   |
                   +-> подписанный ID-токен -> kubectl -> Kubernetes API
```

Keycloak обращается к каталогу по защищённому соединению, ищет запись в области `Users DN` и в сценарии лекции проверяет пароль через LDAP bind. Настроенный mapper добавляет сведения о группах в токен. Kubernetes получает идентичность из токена, а RBAC связывает пользователя или группы с разрешениями.

Наличие группы в каталоге ещё не выдаёт права в Kubernetes: нужны передача соответствующего claim, настройка его чтения API-сервером и подходящая привязка RBAC. [Аутентификация OIDC в Kubernetes](https://kubernetes.io/docs/reference/access-authn-authz/authentication/#openid-connect-tokens).

## 3. TLS сервера, сертификат клиента и kubeconfig

Слайды 7-9.

Три способа аутентификации из лекции: OIDC-токен человека, клиентский сертификат и токен ServiceAccount приложения.

**Сертификат API-сервера** позволяет клиенту проверить сервер и установить защищённое TLS-соединение. `kubectl` проверяет имя или адрес сервера, срок действия сертификата и доверие к подписи через CA из kubeconfig. На слайде для RKE2 указан каталог `/var/lib/rancher/rke2/server/tls` на server-узле.

**Клиентский сертификат** служит для представления самого клиента. API-сервер проверяет сертификат, клиент доказывает владение приватным ключом. Для соответствующего механизма Kubernetes имя берётся из `CN`, группы - из полей `O`; дальнейшие действия разрешаются через RBAC.

| Что находится в kubeconfig | Для чего используется |
| --- | --- |
| Адрес Kubernetes API | Куда отправлять запрос |
| CA или путь к нему | Как проверить сертификат сервера |
| Клиентский сертификат и приватный ключ либо ссылки на них | Как аутентифицировать клиента при сертификатном доступе |
| Настройки получения токена | Как аутентифицировать клиента при токенном доступе |

Поля с суффиксом `-data` могут содержать встроенные данные. Base64-представление приватного ключа не делает его открытым для публикации: такой kubeconfig даёт доступ от имени клиента.

TLS защищает канал и позволяет проверить сервер. Клиентская аутентификация и разрешение конкретной операции - отдельные проверки. [Механизмы аутентификации Kubernetes](https://kubernetes.io/docs/reference/access-authn-authz/authentication/).

## 4. ServiceAccount и короткоживущий токен

Слайды 10-12.

**ServiceAccount** - учётная запись для процессов в Kubernetes, привязанная к namespace. Pod выбирает её через `spec.serviceAccountName`.

```yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: sales-report
  namespace: reports
automountServiceAccountToken: false
```

Фрагмент `Deployment.spec.template.spec`:

```yaml
serviceAccountName: sales-report
# containers и остальные поля опущены
```

Здесь автоматическое монтирование токена отключено. ServiceAccount у Pod остаётся, но стандартный файл с API-токеном не появляется автоматически. Такой вариант подходит приложению, которому не требуется этот доступ.

При включённом автомонтировании kubelet получает токен через TokenRequest, монтирует и обновляет его. Стандартный путь:

```text
/var/run/secrets/kubernetes.io/serviceaccount/
  token
  ca.crt
  namespace
```

Токен ServiceAccount - подписанный JWT. В современном варианте с TokenRequest он ограничен сроком действия и предназначенным получателем; также может быть привязан к Pod. API проверяет эти условия и подпись, затем применяет правила авторизации. Запрос передаёт токен в заголовке `Authorization: Bearer <token>` по HTTPS.

Уточнение: `automountServiceAccountToken` можно задать и в Pod; его значение имеет приоритет над значением ServiceAccount. Старые долгоживущие токены в Secret отличаются от описанного механизма TokenRequest. [Настройка ServiceAccount для Pod](https://kubernetes.io/docs/tasks/configure-pod-container/configure-service-account/).

## 5. RBAC: разрешить чтение одного ConfigMap

Слайды 13-14.

Role задаёт действия над ресурсами внутри namespace. RoleBinding связывает эти действия с субъектом доступа. Пример разрешает ServiceAccount `sales-report` читать только ConfigMap `report-config`:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: report-config-reader
  namespace: reports
rules:
  - apiGroups: [""]
    resources: ["configmaps"]
    resourceNames: ["report-config"]
    verbs: ["get"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: report-config-reader
  namespace: reports
subjects:
  - kind: ServiceAccount
    name: sales-report
    namespace: reports
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: report-config-reader
```

Пустая строка в `apiGroups` обозначает основную API-группу. `get` отдельного объекта не даёт `list` всех ConfigMap и не распространяется на Secret.

На слайде проверка выполняется из учебного Pod с `curl` и **доступным токеном**. Для такого эксперимента нужно включить автомонтирование в Pod или отдельно предоставить токен; пример с `automountServiceAccountToken: false` из предыдущего раздела без изменения не подходит.

```bash
SA_DIR=/var/run/secrets/kubernetes.io/serviceaccount
API=https://kubernetes.default.svc

status() {
  printf 'Authorization: Bearer %s\n' "$(cat "$SA_DIR/token")" |
    curl -sS -o /dev/null -w '%{http_code}\n' -H @- \
      --cacert "$SA_DIR/ca.crt" \
      "$API/api/v1/namespaces/reports/$1"
}

status configmaps/report-config
status secrets/report-db
```

Команды выводят только HTTP-статус. При существующем ConfigMap, действительном токене и отсутствии дополнительных разрешений ожидается `200` для ConfigMap и `403` для Secret. Правила RBAC складываются: другая RoleBinding может расширить доступ.

`ca.crt` проверяет сервер, токен представляет `reports/sales-report`, а RBAC определяет доступный ресурс. Основные объекты RBAC также разобраны в [лекции 3](03-kubernetes-resource-management.md).

## 6. Кому нужен пароль от базы

Слайд 15.

| Участник | Необходимый доступ в сценарии |
| --- | --- |
| Разработчик | Смотреть состояние и логи в пределах выданной группы и области |
| Контроллер доставки | Управлять разрешёнными ресурсами целевого namespace |
| Сервис отчётов | Получить учётные данные и читать необходимые данные PostgreSQL |

У доступа должны быть владелец, ограниченная область и способ отзыва. Доступ человека к состоянию приложения и право читать пароль выдаются отдельно.

Дополнительное уточнение: получение секрета через `env` или том не требует выдавать ServiceAccount приложения право `get secrets` через API. При этом возможность создавать Pod или управлять их шаблонами в namespace может позволить подключить находящиеся там Secrets. Поэтому оценивать нужно и права на workloads. [Практики доступа к Secrets](https://kubernetes.io/docs/concepts/security/secrets-good-practices/).

## 7. ConfigMap и Secret

Слайд 16.

Адрес базы и её имя можно передать обычной конфигурацией. Пароль оформляют отдельно:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: report-config
  namespace: reports
data:
  DB_HOST: postgres.example
  DB_NAME: sales
---
apiVersion: v1
kind: Secret
metadata:
  name: report-db
  namespace: reports
type: Opaque
stringData:
  DB_PASSWORD: demo-only
```

`demo-only` - вымышленное учебное значение. В рабочей конфигурации открытый пароль не коммитят.

| Поле Secret | Представление |
| --- | --- |
| `stringData` | Позволяет передать текст; API преобразует его в `data` |
| `data` | Значения представлены в Base64 |

**Base64 является кодированием, а не шифрованием.** Вид объекта Secret не гарантирует, что его содержимое зашифровано в etcd: это зависит от настройки хранения кластера.

## 8. Передача пароля через env или файл

Слайды 17-19.

Вариант с переменной окружения; фрагмент `Deployment.spec.template.spec`:

```yaml
containers:
  - name: report
    # image и другие поля опущены
    env:
      - name: DB_PASSWORD
        valueFrom:
          secretKeyRef:
            name: report-db
            key: DB_PASSWORD
```

Контейнер получает значение при запуске. Обновление Secret не заменяет переменную уже работающего процесса: нужен перезапуск контейнера, например через управляемый rollout Deployment.

Вариант с файлом; альтернативный фрагмент того же уровня:

```yaml
containers:
  - name: report
    # image и другие поля опущены
    volumeMounts:
      - name: db-credentials
        mountPath: /run/secrets/report
        readOnly: true
volumes:
  - name: db-credentials
    secret:
      secretName: report-db
```

Ключ `DB_PASSWORD` становится файлом `/run/secrets/report/DB_PASSWORD`. Secret и Pod находятся в одном namespace.

| Способ | Что происходит при обновлении Secret |
| --- | --- |
| Переменная окружения | Значение работающего процесса сохраняется |
| Обычный Secret-том с каталогом | Kubelet обновляет файлы асинхронно |
| Монтирование через `subPath` | Автоматическое обновление Secret в этом mount не приходит |

При стандартной стратегии `Watch` задержка зависит от цикла синхронизации kubelet и доставки изменения. Мгновенное обновление не гарантируется. Приложение должно открыть обновлённый файл заново, перечитать значение и использовать его для новых подключений. Сам факт смены файла ещё не меняет пароль в существующем пуле соединений. [Обновление Secret-томов](https://kubernetes.io/docs/concepts/configuration/secret/#using-secrets-as-files-from-a-pod).

Управляемое переключение: обновить Secret, выполнить rollout при необходимости, проверить новые подключения каждого Pod. Для внешнего CSI-тома механизм ротации настраивается отдельно.

## 9. Шифрование перед записью в etcd

Слайд 20.

**EncryptionConfiguration** задаёт, как API-сервер шифрует выбранные ресурсы при сохранении. Пример для upstream Kubernetes:

```yaml
apiVersion: apiserver.config.k8s.io/v1
kind: EncryptionConfiguration
resources:
  - resources:
      - secrets
    providers:
      - aescbc:
          keys:
            - name: key1
              secret: "<BASE64_32_BYTES>"
      - identity: {}
```

Заполнитель заменяют Base64-представлением случайного 32-байтового ключа. Ключ хранится отдельно от Git. Это конфигурационный файл API-сервера, его не создают через `kubectl apply` как обычный ресурс.

Каждый kube-apiserver должен получить согласованную конфигурацию через `--encryption-provider-config=<путь>`. Первый provider используется для новых записей; последующие позволяют читать данные в соответствующих форматах. Здесь `identity` позволяет читать старые незашифрованные записи.

Дополнительное уточнение: включение настройки не переписывает автоматически все старые объекты. Для них требуется отдельное перешифрование; до удаления старых ключей и способов чтения нужно проверить миграцию и восстановление. [Шифрование данных в Kubernetes](https://kubernetes.io/docs/tasks/administer-cluster/encrypt-data/).

## 10. Проверка в RKE2 и границы защиты

Слайды 21-22.

На server-узле RKE2 статус проверяют командой:

```bash
sudo rke2 secrets-encrypt status
```

В документации RKE2 для стандартной конфигурации указан provider `aescbc`; фактическую настройку конкретного кластера нужно проверять. Для нескольких server-узлов важны согласованность конфигурации и стадия перешифрования. [Шифрование Secrets в RKE2](https://docs.rke2.io/security/secrets_encryption).

В учебной проверке создают пробный Secret и исследуют его запись непосредственно в etcd: префикс `k8s:enc:` подтверждает шифрование этой записи. Настройка или статус не доказывают, что уже переписаны все старые Secrets. Чтение через `kubectl get secret` тоже не проверяет формат хранения: API возвращает расшифрованные данные пользователю с подходящими правами.

| Где находится секрет | От чего зависит защита |
| --- | --- |
| Зашифрованная запись или снимок etcd | Доступность ключа расшифровки и защита резервных копий |
| Ответ Kubernetes API | Аутентификация и права доступа |
| Git, лог CI, артефакт сборки | Процесс доставки и доступ к этим системам |

Шифрование etcd не убирает открытый пароль из Git или логов. Для восстановления снимка нужны соответствующие ключи, поэтому их хранение и проверка восстановления входят в эксплуатацию.

## 11. Secret создаётся отдельно от GitOps

Слайд 23.

Самый прямой вариант: администратор создаёт Secret `report-db` в `reports`, а Git хранит Deployment со ссылкой на него.

```text
Администратор -> Secret в Kubernetes -> env или том Pod
Git -> Argo CD -> описание приложения со ссылкой на Secret
```

Пароль не нужен в Git для того, чтобы приложение могло использовать Secret. Но создание, обновление и восстановление этого объекта становятся отдельной обязанностью: одного репозитория манифестов недостаточно для полного восстановления окружения.

## 12. SOPS: зашифрованные значения в Git

Слайды 24-26.

**SOPS** шифрует значения файла и сохраняет необходимые метаданные рядом с ними:

1. Создаёт ключ данных для файла.
2. Шифрует этим ключом чувствительные значения YAML.
3. Защищает ключ данных через age или KMS и записывает результат в метаданные.
4. При доставке уполномоченная система восстанавливает ключ данных, расшифровывает файл и создаёт Secret.

В Git остаются шифротекст значения и защищённый ключ данных.

**age** - формат и инструмент шифрования. Публичный recipient вида `age1…` можно хранить в конфигурации, приватный ключ вида `AGE-SECRET-KEY-1…` получает только сторона расшифровки. При KMS доступ к расшифровке проверяет сервис управления ключами.

Пример `.sops.yaml`:

```yaml
creation_rules:
  - path_regex: 'report-db[.]yaml$'
    encrypted_regex: '^(data|stringData)$'
    age: '<AGE_PUBLIC_RECIPIENT>'
```

Учебные команды после подстановки публичного recipient и настройки доступа:

```bash
# Зашифровать файл перед добавлением в Git
sops encrypt --in-place report-db.yaml

# В системе доставки расшифровать и передать API по stdin
set -o pipefail
sops decrypt report-db.yaml |
  kubectl apply --server-side -f -
```

Перед коммитом проверяют, что нужные значения заменены на `ENC[…]`, а приватный ключ не попал в репозиторий. После применения появляется обычный Kubernetes Secret. [Документация SOPS](https://getsops.io/docs/).

Уточнение к примеру со слайда: для server-side apply следует подготовить Secret с полем `data`; Kubernetes отмечает ограничения сочетания SSA с `stringData`. Base64 внутри `data` всё равно требует шифрования перед Git. [Поля Secret и server-side apply](https://kubernetes.io/docs/concepts/configuration/secret/#working-with-secrets).

Здесь расшифровка выполняется отдельной системой доставки. Сохранение SOPS-файла в Git само по себе не добавляет Argo CD обработчик расшифровки: такую интеграцию нужно настроить отдельно.

## 13. Sealed Secrets: шифрование для контроллера кластера

Слайды 27-28.

**Sealed Secrets** использует публичный сертификат контроллера целевого кластера:

```text
Secret локально -> kubeseal -> SealedSecret в Git
  -> Argo CD применяет SealedSecret
  -> контроллер расшифровывает -> Kubernetes Secret
```

Приватный ключ остаётся у контроллера. По умолчанию действует scope `strict`: шифротекст связан с именем Secret и namespace. Перенос в другой namespace или переименование требует соответствующей обработки. [Документация Sealed Secrets](https://github.com/bitnami/sealed-secrets#scopes).

Учебный пример с установленными `kubeseal` и контроллером; `sealed-secrets.pem` содержит публичный сертификат целевого контроллера:

```bash
set -o pipefail
kubectl -n reports create secret generic report-db \
  --from-literal=DB_PASSWORD=demo-only \
  --dry-run=client -o yaml |
  kubeseal --cert sealed-secrets.pem --format yaml \
  > report-db.sealed.yaml
```

`--dry-run=client` формирует исходный YAML без создания Secret в API. Полученный файл должен содержать `encryptedData`. В примере пароль вымышленный; для реальных значений способ ввода должен исключать попадание в историю команд и вывод CI.

При ручной учебной проверке:

```bash
kubectl apply -f report-db.sealed.yaml
kubectl -n reports wait --for=condition=Synced \
  sealedsecret/report-db --timeout=60s
kubectl -n reports get secret report-db -o name
```

В GitOps применение файла выполняет Argo CD. Контроллер создаёт обычный Secret, поэтому защита etcd по-прежнему нужна. Для восстановления зашифрованных материалов требуется сохранить ключи контроллера; обновление этих ключей и смена пароля PostgreSQL - разные операции.

## 14. Vault: источник секрета и собственные права

Слайды 29-30.

**Vault KV v2** хранит значения и их версии. В Git можно оставить путь `prod/sales-report`, не сохраняя пароль. В сценарии лекции пароль PostgreSQL меняет отдельный процесс: запись нового значения в KV сама по себе не выполняет смену пароля в базе.

Для CSI показана такая цепочка аутентификации:

1. Провайдер CSI передаёт в Vault токен Kubernetes от имени Pod и имя роли `sales-report`.
2. Vault через Kubernetes проверяет токен; роль ограничивает допустимые ServiceAccount и namespace, здесь `sales-report` в `reports`.
3. Vault выдаёт собственный токен с политикой чтения нужного пути.
4. Провайдер читает разрешённый секрет и доставляет его в Pod.

| Механизм | Что проверяет |
| --- | --- |
| Kubernetes-токен | Идентичность обращающегося workload |
| Роль метода аутентификации Vault | Допустим ли вход этой идентичности |
| Политика Vault | Какие пути и действия разрешены выданному токену |

Получение Kubernetes-токена не означает доступ ко всем секретам Vault. Права в Kubernetes и политики Vault настраиваются отдельно. [Vault Secrets Store CSI provider](https://developer.hashicorp.com/vault/docs/deploy/kubernetes/csi).

## 15. External Secrets Operator: копия в Kubernetes Secret

Слайд 31.

**External Secrets Operator (ESO)** читает внешнее хранилище и создаёт или обновляет обычный Secret.

```yaml
apiVersion: external-secrets.io/v1
kind: ExternalSecret
metadata:
  name: report-db-sync
  namespace: reports
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: vault-team
    kind: SecretStore
  target:
    name: report-db
  data:
    - secretKey: DB_PASSWORD
      remoteRef:
        key: prod/sales-report
        property: password
```

Предполагаются установленный ESO и существующий SecretStore `vault-team` в `reports`, настроенный на нужный mount Vault KV v2, TLS и аутентификацию.

- `secretStoreRef` выбирает способ подключения к Vault.
- `remoteRef.key` задаёт логический путь, `property` - поле `password`.
- `secretKey` задаёт ключ `DB_PASSWORD` в целевом Secret.
- `target.name` выбирает имя `report-db`.
- `refreshInterval` задаёт период обновления из источника.

В этой схеме к Vault обращается ESO с идентичностью, настроенной в SecretStore; приложение использует уже созданный Secret. Копия пароля оказывается в etcd. Обновление ESO не меняет автоматически переменную окружения работающего приложения. [Интеграция ESO с Vault](https://external-secrets.io/latest/provider/hashicorp-vault/).

## 16. Secrets Store CSI: файл из Vault

Слайды 32-33.

**Secrets Store CSI Driver** вместе с провайдером Vault монтирует секрет в Pod. Если синхронизация в Kubernetes Secret не включена, обычный Secret с паролем не создаётся и такой копии в etcd нет.

```yaml
apiVersion: secrets-store.csi.x-k8s.io/v1
kind: SecretProviderClass
metadata:
  name: report-vault
  namespace: reports
spec:
  provider: vault
  parameters:
    roleName: sales-report
    objects: |
      - objectName: "DB_PASSWORD"
        secretPath: "kv/data/prod/sales-report"
        secretKey: "password"
```

Здесь предполагается mount KV v2 с именем `kv`, настроенный адрес и доверие к TLS Vault у провайдера, Kubernetes auth и роль с доступом к нужному пути. `data` в `kv/data/...` относится к API KV v2. В ESO логический путь задаётся с учётом настройки mount и версии в SecretStore; эти два поля нельзя механически копировать друг в друга.

Дополняющий фрагмент `Deployment.spec.template.spec`:

```yaml
serviceAccountName: sales-report
containers:
  - name: report
    # image и другие поля опущены
    volumeMounts:
      - name: vault-secrets
        mountPath: /run/secrets/report
        readOnly: true
volumes:
  - name: vault-secrets
    csi:
      driver: secrets-store.csi.k8s.io
      readOnly: true
      volumeAttributes:
        secretProviderClass: report-vault
```

SecretProviderClass и Pod находятся в `reports`. Приложение читает файл `/run/secrets/report/DB_PASSWORD`. Этот том использует отдельный драйвер для секретов; он не является обычным PV с данными приложения из [лекции 5](05-kubernetes-storage.md). [Параметры провайдера Vault](https://developer.hashicorp.com/vault/docs/deploy/kubernetes/csi/configurations).

Для получения новых значений в уже работающий Pod нужно отдельно настроить автоматическую ротацию драйвера и поддержку провайдера. Проверяют включение `enableSecretRotation`, настройку `rotationPollInterval` и перечитывание файла приложением; интервал не гарантирует мгновенную доставку. [Автоматическая ротация CSI](https://secrets-store-csi-driver.sigs.k8s.io/topics/secret-auto-rotation).

## 17. Где остаются копии секрета

Слайд 34.

| Подход | Что хранится в Git | Источник значения | Обычный Secret в etcd | Что сопровождать |
| --- | --- | --- | --- | --- |
| Secret создаётся отдельно | Ссылка на Secret | Кластер и внешний процесс создания | Да | Создание, обновление и восстановление |
| SOPS | Зашифрованные значения и метаданные | Зашифрованный файл | Да, после применения | Доступ к расшифровке и интеграцию доставки |
| Sealed Secrets | SealedSecret с шифротекстом | Зашифрованный объект | Да, после обработки контроллером | Контроллер и его ключи |
| Vault + ESO | Ссылка на внешний секрет | Vault | Да | SecretStore, права и синхронизацию |
| Vault + CSI | SecretProviderClass и ссылка на него | Vault | Только при включённой синхронизации в Secret | Драйвер, провайдер, права и ротацию |

Наличие копии в etcd и её шифрование - разные вопросы. SOPS и Sealed Secrets защищают представление в Git, а шифрование etcd защищает запись обычного Secret в хранилище кластера.

## 18. Ротация учётных данных без простоя

Слайд 35.

Ротация затрагивает базу, источник секрета, доставку и приложение:

1. **Выпустить новые учётные данные** PostgreSQL с нужными правами.
2. **Обновить источник** и дождаться доставки значения через выбранный механизм.
3. **Переключить потребителей**: перезапустить Pod с `env` или перечитать файл, проверить новые подключения.
4. **Отозвать старые учётные данные** после перехода всех потребителей.

Для работы без простоя нужен период, когда старые и новые учётные данные пригодны для подключения. Если у роли PostgreSQL один пароль, перекрытие можно организовать второй ролью входа с эквивалентными необходимыми правами.

Проверять нужно новое подключение с новыми данными. Успешный старый сеанс ещё не подтверждает, что приложение прочитало обновление. Смена секрета в Vault, обновление Secret и применение значения приложением - отдельные этапы.

## 19. Если пароль попал в Git

Слайд 36.

Удаление строки из текущей версии Git не отзывает пароль. Порядок действий из лекции:

1. Заменить или отозвать скомпрометированные учётные данные; при необходимости завершить активные сеансы.
2. Установить охват: кто имел доступ к репозиторию, какие версии содержат значение, есть ли копии в логах CI и артефактах.
3. Устранить источник утечки в доставке и включить проверку секретов.

Очистка истории может уменьшить распространение значения, но не делает уже раскрытый пароль пригодным для дальнейшего использования.

Понятия для запоминания:

| Понятие | На какой вопрос отвечает |
| --- | --- |
| LDAP | Как обратиться к корпоративному каталогу? |
| OIDC | Как передать приложению проверенную идентичность пользователя? |
| TLS | Как защитить соединение и проверить другую сторону? |
| ServiceAccount | От чьего имени действует процесс в Kubernetes? |
| RBAC | Какие действия над Kubernetes-ресурсами разрешены? |
| Secret | Как представить чувствительные данные в Kubernetes? |
| SOPS / Sealed Secrets | Как хранить зашифрованное представление в Git? |
| Vault | Где хранить секреты и управлять доступом к ним? |
| ESO / Secrets Store CSI | Как доставить значение из внешнего хранилища приложению? |
