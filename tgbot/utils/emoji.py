from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PremiumEmoji:
    id: str
    char: str

    def __str__(self) -> str:
        return f'<tg-emoji emoji-id="{self.id}">{self.char}</tg-emoji>'


SETTINGS = PremiumEmoji("5870982283724328568", "⚙️")
PROFILE = PremiumEmoji("5870994129244131212", "👤")
PEOPLE = PremiumEmoji("5870772616305839506", "👥")
USER_CHECK = PremiumEmoji("5891207662678317861", "👤")
USER_CROSS = PremiumEmoji("5893192487324880883", "👤")
FILE = PremiumEmoji("5870528606328852614", "📁")
SMILE = PremiumEmoji("5870764288364252592", "🙂")
GROWTH = PremiumEmoji("5870930636742595124", "📊")
STATS = PremiumEmoji("5870921681735781843", "📊")
HOME = PremiumEmoji("5873147866364514353", "🏘")
LOCK = PremiumEmoji("6037249452824072506", "🔒")
UNLOCK = PremiumEmoji("6037496202990194718", "🔓")
MEGAPHONE = PremiumEmoji("6039422865189638057", "📣")
CHECK = PremiumEmoji("5870633910337015697", "✅")
CROSS = PremiumEmoji("5870657884844462243", "❌")
PENCIL = PremiumEmoji("5870676941614354370", "🖋")
TRASH = PremiumEmoji("5870875489362513438", "🗑")
DOWN = PremiumEmoji("5893057118545646106", "📰")
CLIP = PremiumEmoji("6039451237743595514", "📎")
LINK = PremiumEmoji("5769289093221454192", "🔗")
INFO = PremiumEmoji("6028435952299413210", "ℹ️")
BOT = PremiumEmoji("6030400221232501136", "🤖")
EYE = PremiumEmoji("6037397706505195857", "👁")
HIDDEN = PremiumEmoji("6037243349675544634", "👁")
SEND = PremiumEmoji("5963103826075456248", "⬆️")
DOWNLOAD = PremiumEmoji("6039802767931871481", "⬇️")
BELL = PremiumEmoji("6039486778597970865", "🔔")
GIFT = PremiumEmoji("6032644646587338669", "🎁")
CLOCK = PremiumEmoji("5983150113483134607", "⏰")
PARTY = PremiumEmoji("6041731551845159060", "🎉")
FONT = PremiumEmoji("5870801517140775623", "🔗")
WRITE = PremiumEmoji("5870753782874246579", "✍️")
MEDIA = PremiumEmoji("6035128606563241721", "🖼")
GEO = PremiumEmoji("6042011682497106307", "📍")
WALLET = PremiumEmoji("5769126056262898415", "👛")
BOX = PremiumEmoji("5884479287171485878", "📦")
CRYPTOBOT = PremiumEmoji("5260752406890711732", "👾")
CALENDAR = PremiumEmoji("5890937706803894250", "📅")
TAG = PremiumEmoji("5886285355279193209", "🏷")
TIME_PASSED = PremiumEmoji("5775896410780079073", "🕓")
APPS = PremiumEmoji("5778672437122045013", "📦")
BRUSH = PremiumEmoji("6050679691004612757", "🖌")
ADD_TEXT = PremiumEmoji("5771851822897566479", "🔡")
RESIZE = PremiumEmoji("5778479949572738874", "↔️")
MONEY = PremiumEmoji("5904462880941545555", "🪙")
SEND_MONEY = PremiumEmoji("5890848474563352982", "🪙")
RECEIVE_MONEY = PremiumEmoji("5879814368572478751", "🏧")
CODE = PremiumEmoji("5940433880585605708", "🔨")
LOADING = PremiumEmoji("5345906554510012647", "🔄")

BACK_TEXT = "◁ Назад"
