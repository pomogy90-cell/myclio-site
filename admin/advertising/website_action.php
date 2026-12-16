<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/website_queue.php';
function websiteRefreshAction(array $post,callable $authorize,callable $verifyCsrf): bool {
    if (($post['action']??null)!=='website_refresh'||!is_string($post['csrf']??null)||!is_string($post['from']??null)||!is_string($post['to']??null)) return false;
    return enqueueWebsitePeriod($post['from'],$post['to'],$authorize,static fn()=> $verifyCsrf($post['csrf'])===true);
}
