<?php
declare(strict_types=1);

const SOURCE_FIELD = 'Backend ticket ID';
const METADATA_FIELD = 'Backend ticket data';
const MAX_BODY_BYTES = 2 * 1024 * 1024;

function respond(int $status, array $data): never
{
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode($data, JSON_THROW_ON_ERROR);
    exit;
}

function reserveField(mysqli $db, string $prefix, int $category, string $label, string $type, array $options): array
{
    $categories = json_encode([(string) $category], JSON_THROW_ON_ERROR);
    $fields = $db->query("SELECT id, `use`, name, type, category FROM `{$prefix}custom_fields` ORDER BY id")->fetch_all(MYSQLI_ASSOC);
    foreach ($fields as $field) {
        $names = json_decode($field['name'] ?? '', true);
        if (($names['English'] ?? null) === $label) {
            if ($field['use'] !== '2' || $field['type'] !== $type || $field['id'] < 1 || $field['id'] > 100) {
                throw new RuntimeException('An integration custom field has an incompatible configuration');
            }
            $changed = $field['category'] !== $categories;
            if ($changed) {
                $db->execute_query("UPDATE `{$prefix}custom_fields` SET category = ? WHERE id = ?", [$categories, $field['id']]);
            }
            return [(int) $field['id'], $changed];
        }
    }

    foreach (array_reverse($fields) as $field) {
        $id = (int) $field['id'];
        if ($id < 1 || $id > 100 || $field['use'] !== '0' || !empty($field['name'])) {
            continue;
        }
        if ($db->query("SELECT id FROM `{$prefix}tickets` WHERE `custom{$id}` <> '' LIMIT 1")->num_rows !== 0) {
            continue;
        }
        $db->execute_query(
            "UPDATE `{$prefix}custom_fields`
             SET `use` = '2', `place` = '0', `req` = '0', type = ?, category = ?, name = ?, `value` = ?
             WHERE id = ? AND `use` = '0' AND COALESCE(name, '') = ''",
            [
                $type, $categories,
                json_encode(['English' => $label], JSON_THROW_ON_ERROR),
                json_encode($options, JSON_THROW_ON_ERROR), $id,
            ],
        );
        if ($db->affected_rows === 1) {
            return [$id, true];
        }
    }
    throw new RuntimeException('No unused HESK custom field is available');
}

function storageText(string $value, ?int $limit = null): string
{
    $escaped = htmlspecialchars($value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
    $escaped = mb_encode_numericentity($escaped, [0x10000, 0x10ffff, 0, 0xffffff], 'UTF-8');
    if ($limit !== null && mb_strlen($escaped, 'UTF-8') > $limit) {
        $escaped = mb_substr($escaped, 0, $limit - 1, 'UTF-8') . '…';
    }
    return $escaped;
}

function linkRequester(mysqli $db, string $prefix, int $ticketId, string $name, ?string $email): void
{
    if ($db->execute_query(
        "SELECT id FROM `{$prefix}ticket_to_customer` WHERE ticket_id = ? AND customer_type = 'REQUESTER' LIMIT 1",
        [$ticketId],
    )->num_rows !== 0) {
        return;
    }
    $customer = $email === null ? null : $db->execute_query(
        "SELECT id FROM `{$prefix}customers` WHERE email = ? ORDER BY verified DESC, id LIMIT 1",
        [$email],
    )->fetch_assoc();
    if ($customer === null) {
        $db->execute_query("INSERT INTO `{$prefix}customers` (name, email) VALUES (?, ?)", [$name, $email]);
    }
    $customerId = $customer['id'] ?? $db->insert_id;
    $db->execute_query(
        "INSERT INTO `{$prefix}ticket_to_customer` (ticket_id, customer_id, customer_type) VALUES (?, ?, 'REQUESTER')",
        [$ticketId, $customerId],
    );
}

function importTicket(mysqli $db, string $prefix, string $cacheDir, stdClass $body): array
{
    $category = $db->query("SELECT id FROM `{$prefix}categories` WHERE name = 'auto' ORDER BY id LIMIT 1")->fetch_assoc();
    if ($category === null) {
        $order = $db->query("SELECT LEAST(COALESCE(MAX(cat_order), 0) + 10, 65535) FROM `{$prefix}categories`")->fetch_row()[0];
        $db->execute_query(
            "INSERT INTO `{$prefix}categories` (name, cat_order, type, autoassign) VALUES ('auto', ?, '1', '0')", [$order],
        );
    }
    $categoryId = (int) ($category['id'] ?? $db->insert_id);
    [$source, $sourceChanged] = reserveField(
        $db, $prefix, $categoryId, SOURCE_FIELD, 'text', ['max_length' => 36, 'default_value' => ''],
    );
    [$metadataSlot, $metadataChanged] = reserveField(
        $db, $prefix, $categoryId, METADATA_FIELD, 'textarea', ['rows' => 12, 'cols' => 60],
    );
    if ($sourceChanged || $metadataChanged) {
        foreach (glob($cacheDir . '/cf_*.cache.php') ?: [] as $file) {
            unlink($file);
        }
    }

    $ticket = $db->execute_query(
        "SELECT id, trackid, u_name, u_email FROM `{$prefix}tickets` WHERE `custom{$source}` = ? LIMIT 1",
        [$body->source_id],
    )->fetch_assoc();
    if ($ticket !== null) {
        linkRequester($db, $prefix, (int) $ticket['id'], $ticket['u_name'], $ticket['u_email'] ?: null);
        return [200, ['hesk_id' => (int) $ticket['id'], 'trackid' => $ticket['trackid']]];
    }

    $emailInput = trim($body->email ?? '');
    $email = strlen($emailInput) <= 255 && filter_var($emailInput, FILTER_VALIDATE_EMAIL) ? $emailInput : null;
    $name = storageText(trim($body->name ?? '') ?: ($email ?? 'Backend'), 255);
    $subject = storageText(trim($body->subject) !== '' ? $body->subject : '(No subject)', 255);
    $message = $body->message ?? html_entity_decode(strip_tags($body->metadata->message_html ?? ''), ENT_QUOTES, 'UTF-8');
    $message = nl2br(storageText($message));
    if ($email === null && $emailInput !== '') {
        $body->metadata->email = $body->email;
    }
    if (storageText($body->subject) !== $subject) {
        $body->metadata->subject = $body->subject;
    }
    if (isset($body->name) && storageText($body->name) !== $name) {
        $body->metadata->name = $body->name;
    }
    $metadata = json_encode($body->metadata, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
    if (strlen($metadata) < 32768) {
        $pretty = json_encode($body->metadata, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
        if (strlen($pretty) <= MAX_BODY_BYTES) {
            $metadata = $pretty;
        }
    }

    do {
        $random = strtoupper(bin2hex(random_bytes(5)));
        $trackid = substr($random, 0, 3) . '-' . substr($random, 3, 3) . '-' . substr($random, 6);
        $exists = $db->execute_query("SELECT id FROM `{$prefix}tickets` WHERE trackid = ? LIMIT 1", [$trackid]);
    } while ($exists->num_rows !== 0);

    $columns = ['trackid', 'category', 'priority', 'u_name', 'u_email', 'subject', 'message', 'message_html',
        'attachments', 'merged', 'history'];
    $values = [$trackid, $categoryId, $body->priority ?? 3, $name, $email ?? '', $subject, $message, $message,
        '', '', '<li class="smaller">Submitted by backend</li>'];
    for ($i = 1; $i <= 100; $i++) {
        $columns[] = 'custom' . $i;
        $values[] = match ($i) {
            $source => $body->source_id,
            $metadataSlot => nl2br(storageText($metadata)),
            default => '',
        };
    }
    $columnList = '`' . implode('`, `', $columns) . '`';
    $placeholders = implode(', ', array_fill(0, count($values), '?'));
    $db->execute_query("INSERT INTO `{$prefix}tickets` ($columnList, dt) VALUES ($placeholders, NOW())", $values);
    $ticketId = (int) $db->insert_id;
    linkRequester($db, $prefix, $ticketId, $name, $email);
    return [201, ['hesk_id' => $ticketId, 'trackid' => $trackid]];
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    respond(405, ['error' => 'method_not_allowed']);
}
$token = getenv('HESK_BRIDGE_TOKEN');
if ($token === false || strlen($token) < 32 || !ctype_alnum($token)) {
    respond(503, ['error' => 'bridge_not_configured']);
}
if (!hash_equals('Bearer ' . $token, $_SERVER['HTTP_AUTHORIZATION'] ?? '')) {
    respond(401, ['error' => 'unauthorized']);
}

$raw = file_get_contents('php://input', false, null, 0, MAX_BODY_BYTES + 1);
if ($raw === false || strlen($raw) > MAX_BODY_BYTES) {
    respond(413, ['error' => 'body_too_large']);
}
$body = json_decode($raw);
if (!$body instanceof stdClass || !is_string($body->source_id ?? null)
    || !preg_match('/\A[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\z/', $body->source_id)
    || !is_string($body->subject ?? null) || !(($body->metadata ?? null) instanceof stdClass)
    || (isset($body->priority) && !in_array($body->priority, [0, 1, 2, 3], true))) {
    respond(422, ['error' => 'invalid_ticket']);
}
foreach (['message', 'name', 'email'] as $field) {
    if (isset($body->$field) && !is_string($body->$field)) {
        respond(422, ['error' => 'invalid_ticket']);
    }
}
if (isset($body->metadata->message_html) && !is_string($body->metadata->message_html)) {
    respond(422, ['error' => 'invalid_ticket']);
}

define('IN_SCRIPT', 1);
define('HESK_PATH', __DIR__ . '/');
ini_set('display_errors', '0');
try {
    require HESK_PATH . 'hesk_settings.inc.php';
    $prefix = $hesk_settings['db_pfix'];
    if (!preg_match('/\A[A-Za-z0-9_]*\z/', $prefix)) {
        throw new RuntimeException('Invalid HESK table prefix');
    }
    mysqli_report(MYSQLI_REPORT_ERROR | MYSQLI_REPORT_STRICT);
    [$host, $port] = array_pad(explode(':', $hesk_settings['db_host'], 2), 2, null);
    $db = mysqli_init();
    $db->options(MYSQLI_OPT_CONNECT_TIMEOUT, 3);
    $db->real_connect($host, $hesk_settings['db_user'], $hesk_settings['db_pass'],
        $hesk_settings['db_name'], $port === null ? null : (int) $port);
    $db->set_charset('utf8mb4');
    // MyISAM не поддерживает транзакции. Маркер записывается вместе с тикетом.
    $lock = hash('sha256', $hesk_settings['db_name'] . ':' . $prefix . ':ai-hakaton-ticket');
    if ((int) $db->execute_query('SELECT GET_LOCK(?, 3)', [$lock])->fetch_row()[0] !== 1) {
        respond(503, ['error' => 'bridge_busy']);
    }
    try {
        [$status, $result] = importTicket($db, $prefix, HESK_PATH . $hesk_settings['cache_dir'], $body);
    } finally {
        $db->execute_query('SELECT RELEASE_LOCK(?)', [$lock]);
        $db->close();
    }
    respond($status, $result);
} catch (Throwable $error) {
    error_log('HESK bridge: ' . get_class($error) . ' (' . $error->getCode() . ')');
    respond(500, ['error' => 'hesk_write_failed']);
}
