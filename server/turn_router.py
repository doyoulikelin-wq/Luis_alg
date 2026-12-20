"""Select one App answer path before saving the question; never write or charge here."""
from dataclasses import dataclass
from typing import Literal

import advisory
import chat_images
import feng_shui
import ripple_chat
import shape_context
import shape_knowledge
import storage as db


@dataclass(frozen=True)
class Route:
    kind: Literal['feng_shui', 'image', 'image_intent', 'ripple', 'chat', 'shape', 'mechanism']
    selected: dict | None = None
    reading: ripple_chat.Reading | None = None
    topic: str | None = None

    @property
    def local(self):
        # These answers are published only after committing the answer and quota.
        return self.kind in ('shape', 'mechanism')


def validate_attachment(requested, profile, revision):
    """Keep the wire attachment for replay and the recomputed card for explanation."""
    if requested is None:
        return None, None
    if ripple_chat.is_card(requested):
        return requested, ripple_chat.validate(requested, profile, revision)
    return shape_context.validate(requested, profile, revision), None


def select(con, thread, question, profile, revision, missing, body, shape, captured):
    """Read history in the same snapshot as the profile, before inserting this turn."""
    previous_layout = db.last_feng_shui(con, thread)
    layout = feng_shui.select(question, previous_layout)
    if 'image_jpeg' in body:
        if layout or (previous_layout and question == chat_images.DEFAULT_QUESTION):
            return Route('feng_shui')
        if feng_shui.check_photo(question, previous_layout):
            return Route('image_intent', selected=shape)
        return Route('image', selected=shape)
    reading = None if layout else ripple_chat.select(
        con, thread, question, profile, revision, missing, body.get('observation_context'), shape,
        captured, removed='shape_context' in body and shape is None)
    if reading:
        return Route('ripple', reading=reading)

    # Null means the user removed the attachment. Only absence permits history lookup.
    selected = None if captured else shape
    if not missing and 'shape_context' not in body and shape_context.refers_to_history(question):
        previous = db.prior_shape(con, thread, revision)
        if not ripple_chat.is_card(previous):
            selected = previous
    if layout:
        # An ongoing translation may still redirect to a versioned orbit explanation.
        return Route('feng_shui', selected=selected)

    personal = (not shape_knowledge.text_task(question) and not shape_knowledge.other_science_question(question)
                and shape_context.asks_reading(question, selected))
    if personal and shape_context.personal_detail(question, selected):
        return Route('shape', selected=selected)
    topic = shape_knowledge.classify(
        question, previous_mechanism=db.last_mechanism(con, thread),
        in_shape_context=shape_context.asks_about_model(question, selected),
        personal_reading=personal and selected is not None)
    if topic:
        return Route('mechanism', selected=selected, topic=topic)
    return Route('shape' if personal else 'chat', selected=selected)


def generate(route, question, profile, body, options):
    """Run the selected model outside a write transaction, or defer a local answer."""
    context = options['lookup'](question)
    delta = options.get('on_delta')
    missing = options['missing_birth']
    if route.kind == 'image_intent':
        route = (Route('feng_shui') if feng_shui.photo_layout(question, context)
                 else Route('image', selected=route.selected))
    if route.kind == 'image':
        text = chat_images.answer(question, body['image_jpeg'], context, profile, route.selected, delta)
        return route, text, [], None
    if route.kind == 'ripple':
        text, citations = ripple_chat.answer(
            question, context, route.reading, missing, delta, options.get('on_progress'))
        return route, text, citations, None

    if route.kind == 'feng_shui' and ('image_jpeg' in body or not feng_shui.text_agreement(context)):
        text = feng_shui.Request()
    else:
        native = None if missing else body.get('analysis_input')
        text, citations = advisory.answer(question, context, profile, native, **options)
    if isinstance(text, shape_knowledge.MechanismRequest):
        # Semantic routing must go through the same atomic quota check as direct matches.
        return Route('mechanism', selected=route.selected, topic=text.topic), None, [], None
    if isinstance(text, feng_shui.Request):
        answer, citations, detail = feng_shui.answer(
            question, context, image=body.get('image_jpeg'), on_progress=options.get('on_progress'))
        return Route('feng_shui'), answer, citations, detail
    return route, text, citations, None


def local_answer(route, question, profile, missing, *, quota_allowed):
    if route.kind == 'mechanism':
        if not quota_allowed:
            return '关于「命的形状」背后的算法，我们今天先聊到这里，明天可以接着聊。你的个人星图和其他问题，现在仍然可以问我。'
        version = route.selected.get('version') if route.selected else None
        return shape_knowledge.explain(route.topic, question, version=version)
    if missing:
        return advisory.birth_notice(missing)
    return shape_context.describe(question, route.selected, profile)
