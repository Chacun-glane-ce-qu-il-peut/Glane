# Module qui encapsule la gestion des formats, des infos sur les videos etc
from PIL import Image
from io import BytesIO
from anytree import Node, RenderTree

class Formatter:
    def __init__(self, infos = None):
        self.infos = infos

    def filter_formats(self, formats):
        format_list = []
        backup_formats = [] # list of formats if no valid format is found at fisrt try
        #ignored_formats = ['mhtml', '3gp', 'flv', 'mov', 'ts']
        ignored_formats = []
        ignored_resolutions = ['80x45', '160x90', '256x144']

        for format in formats:
            id = format.get('format_id')
            ext = format.get('ext')
            resolution = format.get('resolution')
            abr = format.get('abr')
            acodec = format.get('acodec')
            vcodec = format.get('vcodec')
            if not resolution and format.get('width') and format.get('height'):
                resolution = f"{format.get('width')}x{format.get('height')}"

            quality = abr if resolution == 'audio only' else resolution
            size = format.get('filesize') or format.get('filesize_approx')

            # On ignore les formats et résolutions non désirés: cest bien mais si on trouve aucun format ce serait bien de diminuer les cdts
            # en faisant par exemple une deuxieme liste plus grosse qui prend les formats meme si size == None
            if ext in ignored_formats or resolution in ignored_resolutions or quality == None:
                continue

            format = {'type': 'audio' if resolution == 'audio only' else 'video',
                    'ext': ext,
                    'quality': abr if resolution == 'audio only' else resolution,
                    'abr': abr,
                    'resolution': resolution,
                    'size': size,
                    'id': id,
                    'acodec': acodec,
                    'vcodec': vcodec
                }
            backup_formats.append(format)
            if size != None:
                format_list.append(format)
                
        # If no valid format found, return the backup formats
        if not format_list and backup_formats:
            return backup_formats
        return format_list
  

    # downloader extracts a lot of infos, filter it to get dictionnaries like 
    # {'title': info.get('title'), 'uploader': info.get('uploader'), 'upload_date': info.get('upload_date'), 'duration': info.get('duration'), 'thumbnail': info.get('thumbnail'), 'formats': format_list}
    def filter_infos(self, infos):
        needed_infos = {'title': infos.get('title'),
            'uploader': infos.get('uploader'),
            'upload_date': infos.get('upload_date'),
            'duration': infos.get('duration'),
            'thumbnail': infos.get('thumbnail'),
            'formats': self.filter_formats(infos.get('formats')),
            'id': infos.get('id')
            }
        return needed_infos
    

    def formate_date(self, date_str):
        """ date_str is in the format 'YYYYMMDD', return 'MM/DD/YYYY' """
        if date_str is None:
            return "Unknown"
        if len(date_str) != 8:
            return date_str
        year = date_str[:4]
        month = date_str[4:6]
        day = date_str[6:8]
        return f"{month}/{day}/{year}" #US format

    
    def formate_duration(self, duration):
        """from seconds to hh:mm:ss (like youtube)"""
        if duration == None:
            return duration
        h = duration // 3600
        m = (duration % 3600) // 60
        s = duration % 60
        if h > 0:
            return f"{h}:{m:02}:{s:02}"
        else:
            return f"{m}:{s:02}"
    
    # à partir du tableau de formats, on renvoie un arbre type -> ext -> quality -> size pour faciliter le choix des formats dans le gui
    def formate_formats(self, formats): 
        formats = self.formate_quality(formats) 
        formats = self.formate_sizes(formats)
        root = self.build_anytree(formats) 
        #print(RenderTree(root))  # Uncomment to print the tree structure in the console
        return root
        
    def formate_image(self, image_bytes):
        """Convert image bytes to a format that can be displayed in the GUI"""
        return Image.open(BytesIO(image_bytes))
    
    
    def formate_infos(self, filtered_infos):
        """ Format the video infos to be displayed in the GUI """
        formated_infos = {
            'title': filtered_infos['title'],
            'uploader': filtered_infos['uploader'],
            'upload_date': self.formate_date(filtered_infos['upload_date']),
            'duration': self.formate_duration(filtered_infos['duration']),
            'thumbnail': self.formate_image(filtered_infos['thumbnail']),
            'formats': self.formate_formats(filtered_infos['formats']),
            'id': filtered_infos['id']
        }
        return formated_infos
    
    def formate_quality(self, formats):
        for format in formats:
            if format['type'] == 'audio':
                format['quality'] = f"{round(format['quality'])} kbps" # kbits/s
            else:
                # Convert resolution to a more readable format, e.g., '1920x1080' to '1080p'
                if 'x' in format['quality']:
                    width, height = map(int, format['quality'].split('x')) # creates a list of integers (1920, 1080) from '1920x1080'
                    format['quality'] = f"{min(width, height)}p"
        return formats

    # o to Mo: appelé dans formate_formats pour afficher la taille des fichiers car celle-ci est contenue dans chaque format de format_list
    def formate_sizes(self, formats):
        for format in formats:
            if format['size'] is not None:
                format['size'] = self.formate_size(format['size'])
            print(format)
        return formats
    
    def formate_size(self, size):
        return f"{round(size / 1048576, 1)} Mo"  #(1 Mo = 1024 * 1024 o), 1 décimale pour l'affichage
    
    def get_or_create_node(self, parent, name, nodes):
        """
        Utility function that searches for a node in the parent's list of children 
        by name and returns it if it exists, otherwise creates a new node.
        The nodes dictionary can be used to keep track of nodes already created.
        """
        # La clé unique pour identifier le nœud peut combiner le parent (ou la hiérarchie) et le nom
        key = (id(parent), name)
        if key in nodes:
            return nodes[key]
        else:
            node = Node(name, parent=parent)
            nodes[key] = node
            return node
        
    def build_anytree(self, formats, keys = ['type', 'ext', 'quality']):
        """
        Builds an AnyTree from a list of dictionaries by successively grouping
        successively by the indicated keys.
        """
        nodes = {}  # dictionnaire pour stocker les nœuds déjà créés et éviter les doublons
        root = Node("root")
        
        for format in formats:
            #print(format)
            current_parent = root
            for key in keys:
                value = format[key]
                # Crée ou récupère le nœud correspondant pour ce niveau
                current_parent = self.get_or_create_node(current_parent, str(value), nodes)
            
            # À ce stade, "current_parent" correspond au nœud feuille associé à cette branche, càd quality.
            # On stock le format (dico avec toutes les infos correspondantes) dans cette node feuille
            current_parent.format = format
            # On stocke la valeur size (càd la taille du fichier pour ce format) dans l'attribut "size" de ce nœud.
            #current_parent.file_size = self.formate_size(format["size"])
            # On stocke l'id associé à ce format
            #current_parent.id = format["id"]
        return root
    

        
    
    

        

    

    