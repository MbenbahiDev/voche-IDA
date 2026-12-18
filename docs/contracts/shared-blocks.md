# Shared contract: trust labels, 4 tags, reports, private files, Requests, messaging and flagging

What every public block has in common. Developer 2 (Philip) provides it, Developer 1 (Gideon) uses it on cards, topic pages, search, guides, reviews and trials.

Changes go through a pull request reviewed by both of us, and update these together:

| What | Backend | Frontend |
|---|---|---|
| Labels and tags | `backend/app/schemas/blocks.py` | `frontend/src/types/blocks.ts` |
| Reports | `backend/app/schemas/moderation.py` | `frontend/src/types/blocks.ts` |
| Report values in the database | `007_content_moderation.sql` and `schema.sql` | |
| Private file links | `backend/app/services/storage_service.py`, `backend/app/schemas/files.py` | `frontend/src/lib/privateLinks.ts` |
| Requests | `backend/app/schemas/request.py`, `backend/app/services/request_service.py` | `frontend/src/types/requests.ts`, `frontend/src/components/requests/` |
| Messaging | `backend/app/services/messaging_rules.py`, `backend/app/schemas/messaging.py` | `frontend/src/types/messaging.ts`, `frontend/src/components/messaging/` |

## 1. Trust label

One per block, in a `trust_label` column. The platform sets it; never accept it from the user.

| Value | Shown as | Colour | Default for |
|---|---|---|---|
| `verified_health_worker` | Verified health worker | Teal | Clinical observations |
| `verified_organisation` | Verified organisation | Blue | Organisations, once Security approves them |
| `lived_experience` | Lived experience | Coral | Stories, experience reviews |
| `expert_reviewed` | Expert reviewed | Purple | Guides, treatments, courses, and trials after a review |
| `sponsored` | Sponsored | Amber | Anything a company funds |
| `automated_feed` | Automated feed | Grey | Imported trials and funding calls |

In a migration:

```sql
trust_label VARCHAR(40) NOT NULL DEFAULT 'expert_reviewed',
CONSTRAINT check_guide_trust_label CHECK (trust_label IN (
    'verified_health_worker', 'verified_organisation', 'lived_experience',
    'expert_reviewed', 'sponsored', 'automated_feed'
))
```

On a card or page:

```tsx
import { TrustBadge } from '../components/blocks/TrustBadge';

<TrustBadge label={guide.trust_label} />
```

It has the icon, text and colours for light and dark mode. Please don't restyle it, so it looks the same everywhere.

## 2. The 4 tags

| Tag | Where | Values |
|---|---|---|
| Topic | `block_topics` (`block_type`, `block_id`, `topic_id`), `topic_ids` in the API | Rows of `topics` |
| Place | `place_codes TEXT[]` | ISO 3166 codes or regions: `KE`, `US-CA`, `EAST_AFRICA`. Empty means anywhere |
| Language | `language VARCHAR(10)` | `en`, `fr`, `es`, `ar` |
| Audience | `audience VARCHAR(20)` | `patient` (with caregivers), `health_worker`, `researcher`, `corporate`, `everyone` |

Requests call their audience column `target_audience`, as in the database design; the API still calls it `audience`.

Extend these in your schemas. They check the values, put place codes in capitals and remove repeats:

```python
from app.schemas.blocks import BlockLabels, BlockTags

class CreateGuideRequest(BlockTags):      # the 4 tags
    title: str

class GuideResponse(BlockLabels):         # the 4 tags + trust_label
    id: UUID
    title: str
```

In a migration:

```sql
place_codes TEXT[] NOT NULL DEFAULT '{}',
language VARCHAR(10) NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'fr', 'es', 'ar')),
audience VARCHAR(20) NOT NULL DEFAULT 'everyone'
    CHECK (audience IN ('patient', 'health_worker', 'researcher', 'corporate', 'everyone'))
```

## 3. Reports

`POST /api/v1/moderation/reports` (login required)

```json
{
  "target_type": "trial",
  "target_id": "3f0c...",
  "reason": "side_effect",
  "description": "Optional, up to 2000 characters"
}
```

| Answer | Meaning |
|---|---|
| 201 | Sent to the moderation queue |
| 400 `NOT_REPORTABLE` | This type has no table yet (see below) |
| 400 `OWN_ACCOUNT` | You can't report yourself |
| 404 | It doesn't exist, or isn't public |
| 409 | You already reported it |
| 422 | Unknown type or reason |

**Reasons:** `misinformation`, `harassment`, `spam`, `medical_advice`, `side_effect`, `self_harm`, `inappropriate_content`, `other`. Self-harm goes to the top of the queue and alerts the VOCHE Team; side effects come next and alert it too. Side effects and medical advice get an escalation tag (section 7).

**Types that work now:** `post`, `comment`, `resource`, `user`, `organisation`, `trial`, `event`, `request`, `message`.

**Types reserved for later:** `treatment`, `guide`, `output`, `story`, `experience_review`, `question`, `answer`, `course`, `funding_call`, `group`.

When you create one of those tables, add one entry to `REPORTABLE` in `backend/app/models/moderation_model.py`. That is all the API needs. To filter the admin queue by it, also add a line to `CONTENT_FILTERS` in `frontend/src/pages/Admin/ModerationQueue.tsx`.

```python
"guide": Reportable(
    """
    SELECT id AS target_id, created_by AS author_id, title, body_markdown AS content, TRUE AS visible
    FROM guides WHERE id = ANY($1::uuid[])
    """,
    link="/guides/{id}",
),
```

On a page:

```tsx
import { ReportButton } from '../components/blocks/ReportButton';

<ReportButton type="trial" id={trial.trial_id} />
<ReportButton type="guide" id={guide.id} iconOnly />   {/* small cards */}
```

It opens the report dialog and asks visitors to sign in first. Don't show it on the user's own content. Wherever you show a person (a profile, a directory card), add `<ReportButton type="user" id={person.id} iconOnly />`, as chats and Request answers do.

The old community routes (`POST /api/v1/community/{community_id}/report` and `/api/v1/community/admin/reports`) were removed in milestone 2.4: use `POST /api/v1/moderation/reports` for any content.

## 4. Private files

Licences, verification documents and uploaded resources are kept in private storage: the local
`private_uploads` folder in development, an S3-compatible bucket in production (`STORAGE_BACKEND=s3`).
They are never sent straight from an endpoint. An endpoint checks who is asking, then returns a link
that stops working after `PRIVATE_LINK_MINUTES` (10 by default, always between 5 and 15):

```json
{
  "url": "/api/v1/files/eyJhbGciOi.../licence.pdf",
  "expires_at": "2026-12-16T10:25:00Z",
  "file_name": "licence.pdf",
  "content_type": "application/pdf"
}
```

`url` is a path on the backend with local storage, and a full address straight to the bucket with S3.
Anyone holding the link can open it until it expires, so only hand one out after the access check.

In an endpoint:

```python
from dataclasses import asdict
from app.schemas.files import PrivateFileLink
from app.services.storage_service import get_private_storage, private_link

await get_private_storage().save("trial-documents/abc.pdf", data, "application/pdf")

@router.get("/{trial_id}/document", response_model=PrivateFileLink)
async def trial_document(...):
    # 1. check the person may see it, 2. then:
    link = await private_link("trial-documents/abc.pdf", file_name="protocol.pdf",
                              content_type="application/pdf")   # download=True to download it instead
    if link is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return asdict(link)
```

On a page:

```tsx
import { downloadPrivateFile, openPrivateFile, privateLinkUrl } from '../lib/privateLinks';

await openPrivateFile(() => trialService.getDocumentLink(trialId));   // opens it in a new tab
downloadPrivateFile(link.url);                                         // a link made with download=True
<video src={privateLinkUrl(link.url)} />                               // ask again for a new link when it expires
```

Ask for a new link each time the file is opened; don't save links.

## 5. Requests

A Request is the marketplace block (milestone 2.1): someone asks for people (participants, patient input, a partner, a speaker, a translator) or offers something (a course, mentoring, funding). Report type: `request`.

**Trust label.** Set when the Request is sent, from its author:

| Author | Label |
|---|---|
| Industry, or anyone posting for a corporate organisation | `sponsored` (the organisation's conflicts of interest are shown with it) |
| Posting for a verified organisation | `verified_organisation` |
| A verified health worker | `verified_health_worker` |
| A patient or caregiver | `lived_experience` |
| Anyone else | none: no badge is shown |

**Tags.** `audience` is who can answer; `place_codes`, `language` and `topic_ids` as in section 2. `topic_ids` is a `UUID[]` with no foreign key until the topics table exists. When it lands, Requests can be filtered by topic straight away (`?topic_id=`); tell me if you want the ids checked against the table.

**Showing Requests on topic pages and in search.** Use the listing; it already hides what the member may not see:

```
GET /api/v1/requests?topic_id=<uuid>&place=KE&language=en&type=participants&q=leaflet&sort=newest|deadline&page=1&page_size=20
```

It returns only Requests on the marketplace (`open`, `responses_received`, `matched`), before their deadline, for the member's audience or for everyone. The VOCHE Team sees every audience. If search reads the `requests` table directly, apply the same rules: `RequestModel.listed()` and `request_service.audiences_for()` in the backend.

On the page: `<RequestCard request={request} />` from `frontend/src/components/requests/RequestCard.tsx` (type, trust badge, audience, place, deadline, offer), linking to `/requests/:id`. Add `<ReportButton type="request" id={request.id} />` wherever a Request is shown on its own.

**What's private.** Drafts are seen only by their author. Answers and their files are seen by the author, the person who answered and the VOCHE Team; ratings by the two sides of a match and the VOCHE Team. Security's note is for the author and the VOCHE Team.

**Demand numbers.** Every change of a Request's status adds a row to `marketplace_demand_logs`: the type and tags, never a person. The VOCHE Team reads the totals at `GET /api/v1/requests/demand?days=30`. Don't add personal data to that table.

## 6. Connections and messaging

People connect, block, and write to each other in direct chats or in a Request's group chat (milestone 2.3). Messages are text only; the sender can delete one, nobody can edit. Report type: `message` (only people in the chat can report one; the report keeps a copy of the text).

**Who may contact whom** is decided in one place, `backend/app/services/messaging_rules.py`, in this order:

1. Blocks stop everything, both ways. Refusals never say who blocked whom.
2. Industry accounts need their company verified (the company gate).
3. Companies and patients or caregivers never connect, and only write to each other about a Request the VOCHE Team approved: the company posted it and the patient or caregiver answered it.
4. A Request's author and the people who answered it can always write to each other about it.
5. Otherwise the other person's "who can start a chat with me" setting: everyone; my connections and communities (the default); connections only; nobody.

"Communities" are approved members of the same organisation or working group for now. **When your groups exist**, add shared group membership to `share_community()`; `chat_channels` already allows `community_chat` for a group's own chat.

**Adding a Message button** to a page (a person card, a profile, a topic page):

```tsx
<MessageButton userId={person.id} />                          // frontend/src/components/messaging/MessageButton.tsx
<MessageButton userId={author.id} requestId={request.id} />   // a chat about a Request
```

It opens the existing chat or starts one, and says why when the person doesn't take messages from you. To show or hide buttons beforehand, ask `GET /api/v1/messaging/people/{user_id}?request_id=` (`can_message`, `can_connect` and the reasons).

**Live events.** New and deleted messages reach open tabs on the notifications socket as `chat_message` and `chat_message_deleted`; anything under the React Query key `['messaging']` refreshes on them.

## 7. Flagging and the audit log

**Check the text of every block members write** (stories, experience reviews, questions...) when it is published or edited. One call, after the row is saved:

```python
from app.services.moderation_service import flag_text

check = await flag_text(conn, "story", story_id, title, body)
```

It looks for possible side effects, possible medical advice, self-harm, harassment, misinformation and spam. If something matches, it opens one report on the block in the VOCHE Team's moderation queue; a later edit refreshes that report. It never hides or changes the content.

- **Side effects and medical advice are only ever flagged, never held or deleted**, whatever the score. Possible side effects are tagged `pharmacovigilance` and alert the team; possible medical advice is tagged `legal`.
- For the other rules, `check.held` is true when the text is bad enough to wait for a moderator. Posts and replies do that; decide it for your block.
- The block's type must be in `REPORTABLE` (section 3), so the queue can show its title, author and link.
- The phrases are in `backend/app/core/moderation_rules.py`. It is a starter list in English until the medical team sends theirs.

**Record what the VOCHE Team does.** Every action by Security or an admin goes in the audit log, which can only grow: the database refuses changes and deletions.

```python
from app.services.audit_service import AuditService

await AuditService(conn).log_action(user_id=str(admin["id"]), action="guide.published",
                                    target_type="guide", target_id=str(guide_id), metadata={"title": title})
```

- Name actions `area.what_happened`. Put `reason`, `note` or `title` in `metadata`: the portal shows them. No health data and no message text.
- If members and the team share a route, use `log_if_team(user, ...)`: it records only the team.
- `tests/test_acceptance_dev2.py` lists every staff-only route that changes something. It fails when you add one, until you log it and add it to the list.
- For a new area, add its prefix to `AUDIT_CATEGORIES` (`services/admin_service.py`), `AuditCategory` (`api/v1/system.py`) and the two lists at the top of `frontend/src/pages/Admin/AuditPanel.tsx`.
- Staff-only routes use `team_required` (Security and admins) or `admin_required`, from `api/middleware/admin_middleware.py`.

## Not in this contract yet

- Group membership counting as a shared community, once groups exist
- Checking `topic_ids` against the topics table, once it exists
